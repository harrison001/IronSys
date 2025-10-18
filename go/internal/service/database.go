package service

import (
	"context"
	"fmt"
	"log"

	"github.com/google/uuid"
	"github.com/ironsys/reservation/internal/config"
	"github.com/ironsys/reservation/internal/models"
	"github.com/jackc/pgx/v5/pgxpool"
)

// DatabaseService manages PostgreSQL connections
type DatabaseService struct {
	pool *pgxpool.Pool
	cfg  *config.Config
}

// NewDatabaseService creates a new database service
func NewDatabaseService(cfg *config.Config) *DatabaseService {
	return &DatabaseService{
		cfg: cfg,
	}
}

// Connect establishes database connection pool
func (s *DatabaseService) Connect(ctx context.Context) error {
	poolConfig, err := pgxpool.ParseConfig(s.cfg.DatabaseURL)
	if err != nil {
		return fmt.Errorf("failed to parse database config: %w", err)
	}

	poolConfig.MinConns = int32(s.cfg.DBPoolMinSize)
	poolConfig.MaxConns = int32(s.cfg.DBPoolMaxSize)

	pool, err := pgxpool.NewWithConfig(ctx, poolConfig)
	if err != nil {
		return fmt.Errorf("failed to create connection pool: %w", err)
	}

	// Test connection
	if err := pool.Ping(ctx); err != nil {
		return fmt.Errorf("failed to ping database: %w", err)
	}

	s.pool = pool
	log.Printf("Database pool created: %d-%d connections", s.cfg.DBPoolMinSize, s.cfg.DBPoolMaxSize)
	return nil
}

// Close closes the database connection pool
func (s *DatabaseService) Close() {
	if s.pool != nil {
		s.pool.Close()
		log.Println("Database pool closed")
	}
}

// HealthCheck checks database connectivity
func (s *DatabaseService) HealthCheck(ctx context.Context) error {
	if s.pool == nil {
		return fmt.Errorf("database pool not initialized")
	}
	return s.pool.Ping(ctx)
}

// GetSlot retrieves a slot by ID
func (s *DatabaseService) GetSlot(ctx context.Context, slotID uuid.UUID) (*models.Slot, error) {
	query := `
		SELECT id, name, start_time, end_time, capacity, reserved_count, created_at, updated_at
		FROM slots
		WHERE id = $1
	`

	var slot models.Slot
	err := s.pool.QueryRow(ctx, query, slotID).Scan(
		&slot.ID,
		&slot.Name,
		&slot.StartTime,
		&slot.EndTime,
		&slot.Capacity,
		&slot.ReservedCount,
		&slot.CreatedAt,
		&slot.UpdatedAt,
	)

	if err != nil {
		return nil, err
	}

	return &slot, nil
}

// CheckIdempotency checks if a reservation already exists
func (s *DatabaseService) CheckIdempotency(ctx context.Context, idempotencyKey string) (bool, error) {
	query := `SELECT id FROM reservations WHERE idempotency_key = $1`
	var id uuid.UUID
	err := s.pool.QueryRow(ctx, query, idempotencyKey).Scan(&id)

	if err != nil {
		if err.Error() == "no rows in result set" {
			return false, nil
		}
		return false, err
	}

	return true, nil
}

// CreateReservation creates a new reservation (transactional)
func (s *DatabaseService) CreateReservation(ctx context.Context, req *models.ReservationMessage) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return fmt.Errorf("failed to begin transaction: %w", err)
	}
	defer tx.Rollback(ctx)

	// Check idempotency
	var existingID uuid.UUID
	err = tx.QueryRow(ctx,
		"SELECT id FROM reservations WHERE idempotency_key = $1",
		req.IdempotencyKey,
	).Scan(&existingID)

	if err == nil {
		// Already exists (idempotent)
		log.Printf("Duplicate message (idempotent): %s", req.IdempotencyKey)
		return nil
	}

	// Lock and check slot capacity
	var slot models.Slot
	err = tx.QueryRow(ctx,
		`SELECT id, capacity, reserved_count
		 FROM slots
		 WHERE id = $1
		 FOR UPDATE`,
		req.SlotID,
	).Scan(&slot.ID, &slot.Capacity, &slot.ReservedCount)

	if err != nil {
		return fmt.Errorf("slot not found: %w", err)
	}

	if slot.ReservedCount >= slot.Capacity {
		return fmt.Errorf("slot is full: %s", req.SlotID)
	}

	// Insert reservation
	_, err = tx.Exec(ctx,
		`INSERT INTO reservations (slot_id, user_id, idempotency_key, status, metadata)
		 VALUES ($1, $2, $3, $4, $5)`,
		req.SlotID,
		req.UserID,
		req.IdempotencyKey,
		"confirmed",
		nil, // TODO: handle metadata JSON
	)

	if err != nil {
		return fmt.Errorf("failed to insert reservation: %w", err)
	}

	// Update slot reserved count
	_, err = tx.Exec(ctx,
		`UPDATE slots SET reserved_count = reserved_count + 1 WHERE id = $1`,
		req.SlotID,
	)

	if err != nil {
		return fmt.Errorf("failed to update slot: %w", err)
	}

	// Commit transaction
	if err := tx.Commit(ctx); err != nil {
		return fmt.Errorf("failed to commit transaction: %w", err)
	}

	log.Printf("Reservation created: slot=%s, user=%s, capacity=%d/%d",
		req.SlotID, req.UserID, slot.ReservedCount+1, slot.Capacity)

	return nil
}
