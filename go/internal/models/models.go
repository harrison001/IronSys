package models

import (
	"time"

	"github.com/google/uuid"
)

// ReservationRequest represents a reservation request
type ReservationRequest struct {
	SlotID          uuid.UUID              `json:"slot_id" binding:"required"`
	UserID          uuid.UUID              `json:"user_id" binding:"required"`
	IdempotencyKey  string                 `json:"idempotency_key,omitempty"`
	Metadata        map[string]interface{} `json:"metadata,omitempty"`
}

// ReservationResponse represents a reservation response
type ReservationResponse struct {
	ID        uuid.UUID `json:"id"`
	SlotID    uuid.UUID `json:"slot_id"`
	UserID    uuid.UUID `json:"user_id"`
	Status    string    `json:"status"`
	CreatedAt time.Time `json:"created_at"`
	Message   string    `json:"message"`
}

// SlotResponse represents slot information
type SlotResponse struct {
	ID            uuid.UUID `json:"id"`
	Name          string    `json:"name"`
	StartTime     time.Time `json:"start_time"`
	EndTime       time.Time `json:"end_time"`
	Capacity      int       `json:"capacity"`
	ReservedCount int       `json:"reserved_count"`
	Available     int       `json:"available"`
	CreatedAt     time.Time `json:"created_at"`
	UpdatedAt     time.Time `json:"updated_at"`
	FromCache     bool      `json:"from_cache"`
	Stale         bool      `json:"stale"`
}

// HealthResponse represents health check response
type HealthResponse struct {
	Status    string            `json:"status"`
	Timestamp time.Time         `json:"timestamp"`
	Services  map[string]string `json:"services"`
}

// ErrorResponse represents error response
type ErrorResponse struct {
	Error     string    `json:"error"`
	Detail    string    `json:"detail,omitempty"`
	Timestamp time.Time `json:"timestamp"`
}

// ReservationMessage represents Kafka message
type ReservationMessage struct {
	SlotID         string                 `json:"slot_id"`
	UserID         string                 `json:"user_id"`
	IdempotencyKey string                 `json:"idempotency_key"`
	Metadata       map[string]interface{} `json:"metadata"`
	Timestamp      time.Time              `json:"timestamp"`
}

// DLQMessage represents dead letter queue message
type DLQMessage struct {
	OriginalMessage ReservationMessage `json:"original_message"`
	Error           string             `json:"error"`
	RetryCount      int                `json:"retry_count"`
	Timestamp       time.Time          `json:"timestamp"`
}

// Slot represents a database slot record
type Slot struct {
	ID            uuid.UUID
	Name          string
	StartTime     time.Time
	EndTime       time.Time
	Capacity      int
	ReservedCount int
	CreatedAt     time.Time
	UpdatedAt     time.Time
}

// Reservation represents a database reservation record
type Reservation struct {
	ID             uuid.UUID
	SlotID         uuid.UUID
	UserID         uuid.UUID
	IdempotencyKey string
	Status         string
	CreatedAt      time.Time
	UpdatedAt      time.Time
	Metadata       map[string]interface{}
}
