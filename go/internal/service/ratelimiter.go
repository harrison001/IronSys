package service

import (
	"errors"
	"fmt"
	"sync"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promauto"
)

var (
	rateLimitHits = promauto.NewCounterVec(
		prometheus.CounterOpts{
			Name: "ironsys_rate_limit_hits_total",
			Help: "Total rate limit hits",
		},
		[]string{"endpoint"},
	)

	rateLimitExceeded = promauto.NewCounterVec(
		prometheus.CounterOpts{
			Name: "ironsys_rate_limit_exceeded_total",
			Help: "Total rate limit exceeded",
		},
		[]string{"endpoint"},
	)
)

// ErrRateLimitExceeded is returned when rate limit is exceeded
var ErrRateLimitExceeded = errors.New("rate limit exceeded")

// TokenBucket implements the token bucket rate limiting algorithm
type TokenBucket struct {
	rate       float64
	capacity   float64
	tokens     float64
	lastUpdate time.Time
	mu         sync.Mutex
}

// NewTokenBucket creates a new token bucket
func NewTokenBucket(rate, capacity float64) *TokenBucket {
	return &TokenBucket{
		rate:       rate,
		capacity:   capacity,
		tokens:     capacity,
		lastUpdate: time.Now(),
	}
}

// Consume attempts to consume tokens
func (tb *TokenBucket) Consume(tokens float64) bool {
	tb.mu.Lock()
	defer tb.mu.Unlock()

	now := time.Now()
	elapsed := now.Sub(tb.lastUpdate).Seconds()

	// Refill tokens based on time elapsed
	tb.tokens = min(tb.capacity, tb.tokens+elapsed*tb.rate)
	tb.lastUpdate = now

	// Check if we have enough tokens
	if tb.tokens >= tokens {
		tb.tokens -= tokens
		return true
	}

	return false
}

// GetWaitTime calculates how long to wait for tokens
func (tb *TokenBucket) GetWaitTime(tokens float64) time.Duration {
	tb.mu.Lock()
	defer tb.mu.Unlock()

	if tb.tokens >= tokens {
		return 0
	}

	tokensNeeded := tokens - tb.tokens
	waitSeconds := tokensNeeded / tb.rate
	return time.Duration(waitSeconds * float64(time.Second))
}

func min(a, b float64) float64 {
	if a < b {
		return a
	}
	return b
}

// RateLimiter manages multiple token buckets
type RateLimiter struct {
	buckets map[string]*TokenBucket
	mu      sync.RWMutex
}

// NewRateLimiter creates a new rate limiter
func NewRateLimiter() *RateLimiter {
	rl := &RateLimiter{
		buckets: make(map[string]*TokenBucket),
	}

	// Start cleanup goroutine
	go rl.cleanupOldBuckets()

	return rl
}

// cleanupOldBuckets removes unused buckets periodically
func (rl *RateLimiter) cleanupOldBuckets() {
	ticker := time.NewTicker(5 * time.Minute)
	defer ticker.Stop()

	for range ticker.C {
		rl.mu.Lock()
		// In production, track last access time and remove old buckets
		// For now, we keep all buckets
		rl.mu.Unlock()
	}
}

// getBucket gets or creates a bucket for the key
func (rl *RateLimiter) getBucket(key string, rate, capacity float64) *TokenBucket {
	rl.mu.RLock()
	bucket, exists := rl.buckets[key]
	rl.mu.RUnlock()

	if exists {
		return bucket
	}

	rl.mu.Lock()
	defer rl.mu.Unlock()

	// Double-check after acquiring write lock
	if bucket, exists := rl.buckets[key]; exists {
		return bucket
	}

	bucket = NewTokenBucket(rate, capacity)
	rl.buckets[key] = bucket
	return bucket
}

// CheckRateLimit checks if request is within rate limit
func (rl *RateLimiter) CheckRateLimit(key string, rate, capacity, tokens float64) error {
	bucket := rl.getBucket(key, rate, capacity)

	if !bucket.Consume(tokens) {
		rateLimitExceeded.WithLabelValues(key).Inc()
		waitTime := bucket.GetWaitTime(tokens)
		return fmt.Errorf("%w for '%s'. Retry after %.2f seconds", ErrRateLimitExceeded, key, waitTime.Seconds())
	}

	rateLimitHits.WithLabelValues(key).Inc()
	return nil
}

// CheckIPRateLimit checks IP-based rate limit
func (rl *RateLimiter) CheckIPRateLimit(ip string, rate, capacity float64) error {
	key := fmt.Sprintf("ip:%s", ip)
	return rl.CheckRateLimit(key, rate, capacity, 1.0)
}

// CheckUserRateLimit checks user-based rate limit
func (rl *RateLimiter) CheckUserRateLimit(userID string, rate, capacity float64) error {
	key := fmt.Sprintf("user:%s", userID)
	return rl.CheckRateLimit(key, rate, capacity, 1.0)
}

// CheckEndpointRateLimit checks endpoint-based rate limit
func (rl *RateLimiter) CheckEndpointRateLimit(endpoint string, rate, capacity float64) error {
	key := fmt.Sprintf("endpoint:%s", endpoint)
	return rl.CheckRateLimit(key, rate, capacity, 1.0)
}

// GetStats returns rate limiter statistics
func (rl *RateLimiter) GetStats() map[string]interface{} {
	rl.mu.RLock()
	defer rl.mu.RUnlock()

	return map[string]interface{}{
		"total_buckets": len(rl.buckets),
	}
}
