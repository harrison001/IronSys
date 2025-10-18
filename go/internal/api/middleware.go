package api

import (
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/ironsys/reservation/internal/models"
	"github.com/ironsys/reservation/internal/service"
)

// RateLimitMiddleware applies rate limiting to requests
func (h *Handler) RateLimitMiddleware() gin.HandlerFunc {
	return func(c *gin.Context) {
		clientIP := c.ClientIP()
		endpoint := c.FullPath()

		// IP-based rate limiting
		if err := h.rateLimiter.CheckIPRateLimit(clientIP, 100.0, 200.0); err != nil {
			if errors.Is(err, service.ErrRateLimitExceeded) {
				c.JSON(http.StatusTooManyRequests, models.ErrorResponse{
					Error:     "Rate limit exceeded",
					Detail:    err.Error(),
					Timestamp: time.Now(),
				})
				c.Abort()
				return
			}
		}

		// Endpoint-based rate limiting
		var rate, capacity float64
		if strings.Contains(endpoint, "/reserve") {
			rate, capacity = 500.0, 1000.0
		} else if strings.Contains(endpoint, "/slots") {
			rate, capacity = 2000.0, 4000.0
		} else {
			// Default rate limit
			rate, capacity = 1000.0, 2000.0
		}

		if err := h.rateLimiter.CheckEndpointRateLimit(endpoint, rate, capacity); err != nil {
			if errors.Is(err, service.ErrRateLimitExceeded) {
				c.JSON(http.StatusTooManyRequests, models.ErrorResponse{
					Error:     "Rate limit exceeded",
					Detail:    err.Error(),
					Timestamp: time.Now(),
				})
				c.Abort()
				return
			}
		}

		c.Next()
	}
}

// CORSMiddleware handles CORS
func CORSMiddleware() gin.HandlerFunc {
	return func(c *gin.Context) {
		c.Writer.Header().Set("Access-Control-Allow-Origin", "*")
		c.Writer.Header().Set("Access-Control-Allow-Credentials", "true")
		c.Writer.Header().Set("Access-Control-Allow-Headers", "Content-Type, Content-Length, Accept-Encoding, X-CSRF-Token, Authorization, accept, origin, Cache-Control, X-Requested-With, Idempotency-Key")
		c.Writer.Header().Set("Access-Control-Allow-Methods", "POST, OPTIONS, GET, PUT, DELETE")

		if c.Request.Method == "OPTIONS" {
			c.AbortWithStatus(204)
			return
		}

		c.Next()
	}
}

// RecoveryMiddleware recovers from panics
func RecoveryMiddleware() gin.HandlerFunc {
	return func(c *gin.Context) {
		defer func() {
			if err := recover(); err != nil {
				c.JSON(http.StatusInternalServerError, models.ErrorResponse{
					Error:     "Internal server error",
					Detail:    "An unexpected error occurred",
					Timestamp: time.Now(),
				})
				c.Abort()
			}
		}()
		c.Next()
	}
}
