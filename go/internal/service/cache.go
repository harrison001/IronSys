package service

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"time"

	"github.com/go-redis/redis/v8"
	"github.com/ironsys/reservation/internal/config"
	"github.com/ironsys/reservation/internal/models"
)

// CacheService manages Redis cache with SWR support
// Pillar 1: Parallel Reads (lock-free, cache-first)
type CacheService struct {
	client     *redis.Client
	cfg        *config.Config
	cacheHits  int64
	cacheMisses int64
	swrHits    int64
}

// NewCacheService creates a new cache service
func NewCacheService(cfg *config.Config) *CacheService {
	return &CacheService{
		cfg: cfg,
	}
}

// Connect establishes Redis connection
func (s *CacheService) Connect(ctx context.Context) error {
	opt, err := redis.ParseURL(s.cfg.RedisURL)
	if err != nil {
		return fmt.Errorf("failed to parse Redis URL: %w", err)
	}

	opt.PoolSize = s.cfg.RedisPoolMaxConnections

	s.client = redis.NewClient(opt)

	// Test connection
	if err := s.client.Ping(ctx).Err(); err != nil {
		return fmt.Errorf("failed to ping Redis: %w", err)
	}

	log.Printf("Redis connected: %s", s.cfg.RedisURL)
	return nil
}

// Close closes the Redis connection
func (s *CacheService) Close() error {
	if s.client != nil {
		return s.client.Close()
	}
	return nil
}

// HealthCheck checks Redis connectivity
func (s *CacheService) HealthCheck(ctx context.Context) error {
	if s.client == nil {
		return fmt.Errorf("Redis client not initialized")
	}
	return s.client.Ping(ctx).Err()
}

// Get retrieves a value from cache
func (s *CacheService) Get(ctx context.Context, key string) (map[string]interface{}, error) {
	val, err := s.client.Get(ctx, key).Result()
	if err != nil {
		if err == redis.Nil {
			s.cacheMisses++
			return nil, nil // Not found
		}
		return nil, err
	}

	var data map[string]interface{}
	if err := json.Unmarshal([]byte(val), &data); err != nil {
		return nil, fmt.Errorf("failed to unmarshal cached data: %w", err)
	}

	s.cacheHits++
	return data, nil
}

// GetWithSWR retrieves a value with Stale-While-Revalidate support
// Returns (data, isStale, error)
func (s *CacheService) GetWithSWR(ctx context.Context, key string) (map[string]interface{}, bool, error) {
	// Try fresh data first
	freshData, err := s.Get(ctx, key)
	if err != nil {
		return nil, false, err
	}
	if freshData != nil {
		return freshData, false, nil
	}

	// Try stale data
	staleKey := key + ":stale"
	staleVal, err := s.client.Get(ctx, staleKey).Result()
	if err != nil {
		if err == redis.Nil {
			s.cacheMisses++
			return nil, false, nil
		}
		return nil, false, err
	}

	var staleData map[string]interface{}
	if err := json.Unmarshal([]byte(staleVal), &staleData); err != nil {
		return nil, false, fmt.Errorf("failed to unmarshal stale data: %w", err)
	}

	s.swrHits++
	log.Printf("SWR hit for key: %s", key)
	return staleData, true, nil
}

// Set stores a value in cache with optional TTL
// If enableSWR is true, also stores a stale copy with longer TTL
func (s *CacheService) Set(ctx context.Context, key string, value interface{}, ttl int, enableSWR bool) error {
	data, err := json.Marshal(value)
	if err != nil {
		return fmt.Errorf("failed to marshal data: %w", err)
	}

	if ttl == 0 {
		ttl = s.cfg.RedisCacheTTL
	}

	// Set fresh value
	if err := s.client.Set(ctx, key, data, time.Duration(ttl)*time.Second).Err(); err != nil {
		return fmt.Errorf("failed to set cache: %w", err)
	}

	// Set stale copy for SWR
	if enableSWR {
		staleKey := key + ":stale"
		staleTTL := ttl + s.cfg.RedisSWRTTL
		if err := s.client.Set(ctx, staleKey, data, time.Duration(staleTTL)*time.Second).Err(); err != nil {
			log.Printf("Warning: failed to set stale cache: %v", err)
		}
	}

	log.Printf("Cache SET for key: %s (TTL: %ds)", key, ttl)
	return nil
}

// SetSlot stores slot data in cache
func (s *CacheService) SetSlot(ctx context.Context, slot *models.Slot) error {
	key := fmt.Sprintf("slot:%s", slot.ID)

	data := map[string]interface{}{
		"id":             slot.ID,
		"name":           slot.Name,
		"start_time":     slot.StartTime,
		"end_time":       slot.EndTime,
		"capacity":       slot.Capacity,
		"reserved_count": slot.ReservedCount,
		"available":      slot.Capacity - slot.ReservedCount,
		"created_at":     slot.CreatedAt,
		"updated_at":     slot.UpdatedAt,
	}

	return s.Set(ctx, key, data, s.cfg.RedisCacheTTL, true)
}

// Delete removes a key from cache
func (s *CacheService) Delete(ctx context.Context, key string) error {
	staleKey := key + ":stale"
	return s.client.Del(ctx, key, staleKey).Err()
}

// GetStats returns cache statistics
func (s *CacheService) GetStats() map[string]interface{} {
	total := s.cacheHits + s.cacheMisses
	hitRate := float64(0)
	if total > 0 {
		hitRate = float64(s.cacheHits) / float64(total)
	}

	return map[string]interface{}{
		"hits":           s.cacheHits,
		"misses":         s.cacheMisses,
		"swr_hits":       s.swrHits,
		"hit_rate":       hitRate,
		"total_requests": total,
	}
}
