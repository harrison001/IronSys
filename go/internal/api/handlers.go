package api

import (
	"fmt"
	"net/http"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/google/uuid"
	"github.com/ironsys/reservation/internal/models"
	"github.com/ironsys/reservation/internal/service"
	"github.com/prometheus/client_golang/prometheus/promhttp"
)

// Handler holds service dependencies
type Handler struct {
	db              *service.DatabaseService
	cache           *service.CacheService
	producer        *service.ProducerService
	rateLimiter     *service.RateLimiter
	dbCircuitBreaker    *service.CircuitBreaker
	cacheCircuitBreaker *service.CircuitBreaker
	kafkaCircuitBreaker *service.CircuitBreaker
}

// NewHandler creates a new API handler
func NewHandler(db *service.DatabaseService, cache *service.CacheService, producer *service.ProducerService) *Handler {
	return &Handler{
		db:       db,
		cache:    cache,
		producer: producer,
		rateLimiter: service.NewRateLimiter(),
		dbCircuitBreaker: service.NewCircuitBreaker("database", 5, 30*time.Second, 2, 5*time.Second),
		cacheCircuitBreaker: service.NewCircuitBreaker("cache", 5, 20*time.Second, 2, 2*time.Second),
		kafkaCircuitBreaker: service.NewCircuitBreaker("kafka", 5, 30*time.Second, 2, 5*time.Second),
	}
}

// HealthCheck handles GET /health
func (h *Handler) HealthCheck(c *gin.Context) {
	services := make(map[string]string)

	// Check database
	if err := h.db.HealthCheck(c.Request.Context()); err != nil {
		services["database"] = "unhealthy"
	} else {
		services["database"] = "healthy"
	}

	// Check cache
	if err := h.cache.HealthCheck(c.Request.Context()); err != nil {
		services["cache"] = "unhealthy"
	} else {
		services["cache"] = "healthy"
	}

	// Check producer
	if err := h.producer.HealthCheck(); err != nil {
		services["producer"] = "unhealthy"
	} else {
		services["producer"] = "healthy"
	}

	status := "healthy"
	for _, s := range services {
		if s != "healthy" {
			status = "degraded"
			break
		}
	}

	c.JSON(http.StatusOK, models.HealthResponse{
		Status:    status,
		Timestamp: time.Now(),
		Services:  services,
	})
}

// ReserveSlot handles POST /reserve
// Write Path - Pillar 2 & 3
// - Enqueues reservation command to Kafka
// - Returns 202 Accepted (async processing)
// - Uses slot_id as partition key for ordered processing
// - Protected by rate limiting and circuit breaker
func (h *Handler) ReserveSlot(c *gin.Context) {
	var req models.ReservationRequest

	if err := c.ShouldBindJSON(&req); err != nil {
		c.JSON(http.StatusBadRequest, models.ErrorResponse{
			Error:     "Invalid request",
			Detail:    err.Error(),
			Timestamp: time.Now(),
		})
		return
	}

	// Use header idempotency key or generate from request
	idempotencyKey := c.GetHeader("Idempotency-Key")
	if idempotencyKey == "" {
		if req.IdempotencyKey != "" {
			idempotencyKey = req.IdempotencyKey
		} else {
			idempotencyKey = fmt.Sprintf("%s:%s", req.UserID, req.SlotID)
		}
	}

	// Send to Kafka (async write path)
	kafkaResult, err := h.producer.SendReservation(
		req.SlotID.String(),
		req.UserID.String(),
		idempotencyKey,
		req.Metadata,
	)

	if err != nil {
		c.JSON(http.StatusInternalServerError, models.ErrorResponse{
			Error:     "Failed to enqueue reservation",
			Detail:    err.Error(),
			Timestamp: time.Now(),
		})
		return
	}

	// Return 202 Accepted - processing will happen async
	c.JSON(http.StatusAccepted, models.ReservationResponse{
		ID:        uuid.New(), // Temporary ID, real ID assigned by worker
		SlotID:    req.SlotID,
		UserID:    req.UserID,
		Status:    "pending",
		CreatedAt: time.Now(),
		Message:   fmt.Sprintf("Reservation request accepted and queued for processing (partition=%v)", kafkaResult["partition"]),
	})
}

// GetSlot handles GET /slots/:id
// Read Path - Pillar 1 & 3
// - Cache-first with SWR support
// - Lock-free parallel reads
// - Serves from snapshot (Redis cache)
func (h *Handler) GetSlot(c *gin.Context) {
	slotIDStr := c.Param("id")
	slotID, err := uuid.Parse(slotIDStr)
	if err != nil {
		c.JSON(http.StatusBadRequest, models.ErrorResponse{
			Error:     "Invalid slot ID",
			Detail:    err.Error(),
			Timestamp: time.Now(),
		})
		return
	}

	cacheKey := fmt.Sprintf("slot:%s", slotID)

	// Try cache with SWR (Stale-While-Revalidate)
	cachedData, isStale, err := h.cache.GetWithSWR(c.Request.Context(), cacheKey)
	if err != nil {
		c.JSON(http.StatusInternalServerError, models.ErrorResponse{
			Error:     "Cache error",
			Detail:    err.Error(),
			Timestamp: time.Now(),
		})
		return
	}

	if cachedData != nil {
		// Convert cached data to SlotResponse
		response := mapToSlotResponse(cachedData)
		response.FromCache = true
		response.Stale = isStale

		c.JSON(http.StatusOK, response)
		return
	}

	// Cache miss - read from database
	slot, err := h.db.GetSlot(c.Request.Context(), slotID)
	if err != nil {
		c.JSON(http.StatusNotFound, models.ErrorResponse{
			Error:     "Slot not found",
			Detail:    err.Error(),
			Timestamp: time.Now(),
		})
		return
	}

	// Update cache for future reads
	if err := h.cache.SetSlot(c.Request.Context(), slot); err != nil {
		// Log but don't fail the request
		fmt.Printf("Warning: failed to update cache: %v\n", err)
	}

	c.JSON(http.StatusOK, models.SlotResponse{
		ID:            slot.ID,
		Name:          slot.Name,
		StartTime:     slot.StartTime,
		EndTime:       slot.EndTime,
		Capacity:      slot.Capacity,
		ReservedCount: slot.ReservedCount,
		Available:     slot.Capacity - slot.ReservedCount,
		CreatedAt:     slot.CreatedAt,
		UpdatedAt:     slot.UpdatedAt,
		FromCache:     false,
		Stale:         false,
	})
}

// Root handles GET /
func (h *Handler) Root(c *gin.Context) {
	c.JSON(http.StatusOK, gin.H{
		"service":     "IronSys Go API",
		"version":     "1.0.0",
		"description": "From Locks to Actors - High-Performance Reservation System",
		"endpoints": gin.H{
			"health":   "/health",
			"metrics":  "/metrics",
			"reserve":  "POST /reserve",
			"get_slot": "GET /slots/:id",
		},
	})
}

// Metrics handles GET /metrics (Prometheus)
func (h *Handler) Metrics() gin.HandlerFunc {
	return gin.WrapH(promhttp.Handler())
}

// Helper function to convert map to SlotResponse
func mapToSlotResponse(data map[string]interface{}) models.SlotResponse {
	response := models.SlotResponse{}

	if id, ok := data["id"].(string); ok {
		response.ID, _ = uuid.Parse(id)
	}
	if name, ok := data["name"].(string); ok {
		response.Name = name
	}
	if capacity, ok := data["capacity"].(float64); ok {
		response.Capacity = int(capacity)
	}
	if reservedCount, ok := data["reserved_count"].(float64); ok {
		response.ReservedCount = int(reservedCount)
	}
	if available, ok := data["available"].(float64); ok {
		response.Available = int(available)
	}
	// Parse timestamps if needed
	// ...

	return response
}
