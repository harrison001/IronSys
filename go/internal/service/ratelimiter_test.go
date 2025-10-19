package service

import (
	"sync"
	"testing"
	"time"
)

func TestTokenBucketAllow(t *testing.T) {
	tb := NewTokenBucket(10.0, 20.0) // 10 tokens/sec, capacity 20

	// Should allow initial requests
	for i := 0; i < 20; i++ {
		if !tb.Allow(1.0) {
			t.Errorf("Expected token bucket to allow request %d", i)
		}
	}

	// Should reject when empty
	if tb.Allow(1.0) {
		t.Error("Expected token bucket to reject when empty")
	}
}

func TestTokenBucketRefill(t *testing.T) {
	tb := NewTokenBucket(10.0, 20.0) // 10 tokens/sec

	// Consume all tokens
	for i := 0; i < 20; i++ {
		tb.Allow(1.0)
	}

	// Should reject
	if tb.Allow(1.0) {
		t.Error("Expected rejection when empty")
	}

	// Wait for refill (100ms = 1 token at 10 tokens/sec)
	time.Sleep(150 * time.Millisecond)

	// Should allow after refill
	if !tb.Allow(1.0) {
		t.Error("Expected token bucket to allow after refill")
	}
}

func TestTokenBucketConcurrent(t *testing.T) {
	tb := NewTokenBucket(100.0, 200.0)

	var wg sync.WaitGroup
	allowed := 0
	rejected := 0
	var mu sync.Mutex

	// Concurrent requests
	for i := 0; i < 300; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if tb.Allow(1.0) {
				mu.Lock()
				allowed++
				mu.Unlock()
			} else {
				mu.Lock()
				rejected++
				mu.Unlock()
			}
		}()
	}

	wg.Wait()

	if allowed > 200 {
		t.Errorf("Expected <= 200 allowed, got %d", allowed)
	}

	if rejected < 100 {
		t.Errorf("Expected >= 100 rejected, got %d", rejected)
	}
}

func TestRateLimiterIPLimit(t *testing.T) {
	rl := NewRateLimiter()

	// Should allow within limit
	err := rl.CheckIPRateLimit("192.168.1.1", 10.0, 20.0)
	if err != nil {
		t.Errorf("Expected no error, got %v", err)
	}

	// Consume all tokens
	for i := 0; i < 19; i++ {
		_ = rl.CheckIPRateLimit("192.168.1.1", 10.0, 20.0)
	}

	// Should reject when over limit
	err = rl.CheckIPRateLimit("192.168.1.1", 10.0, 20.0)
	if err == nil {
		t.Error("Expected rate limit error")
	}
}

func TestRateLimiterUserLimit(t *testing.T) {
	rl := NewRateLimiter()

	// Should allow within limit
	err := rl.CheckUserRateLimit("user-123", 5.0, 10.0)
	if err != nil {
		t.Errorf("Expected no error, got %v", err)
	}

	// Different user should have separate limit
	err = rl.CheckUserRateLimit("user-456", 5.0, 10.0)
	if err != nil {
		t.Errorf("Expected no error for different user, got %v", err)
	}
}

func TestRateLimiterEndpointLimit(t *testing.T) {
	rl := NewRateLimiter()

	// Should allow within limit
	err := rl.CheckEndpointRateLimit("/reserve", 100.0, 200.0)
	if err != nil {
		t.Errorf("Expected no error, got %v", err)
	}

	// Different endpoint should have separate limit
	err = rl.CheckEndpointRateLimit("/slots", 100.0, 200.0)
	if err != nil {
		t.Errorf("Expected no error for different endpoint, got %v", err)
	}
}

func TestRateLimiterCleanup(t *testing.T) {
	rl := NewRateLimiter()

	// Create some buckets
	_ = rl.CheckIPRateLimit("192.168.1.1", 10.0, 20.0)
	_ = rl.CheckUserRateLimit("user-123", 5.0, 10.0)

	rl.mu.RLock()
	initialCount := len(rl.ipBuckets) + len(rl.userBuckets)
	rl.mu.RUnlock()

	if initialCount == 0 {
		t.Error("Expected buckets to be created")
	}

	// Wait for buckets to become idle
	time.Sleep(350 * time.Millisecond)

	// Cleanup
	rl.CleanupIdleBuckets()

	rl.mu.RLock()
	finalCount := len(rl.ipBuckets) + len(rl.userBuckets)
	rl.mu.RUnlock()

	if finalCount >= initialCount {
		t.Errorf("Expected cleanup to remove idle buckets, before: %d, after: %d", initialCount, finalCount)
	}
}

func TestRateLimiterIsolation(t *testing.T) {
	rl := NewRateLimiter()

	// Exhaust IP limit for one IP
	for i := 0; i < 20; i++ {
		_ = rl.CheckIPRateLimit("192.168.1.1", 10.0, 20.0)
	}

	// Should reject for exhausted IP
	err := rl.CheckIPRateLimit("192.168.1.1", 10.0, 20.0)
	if err == nil {
		t.Error("Expected rate limit error for exhausted IP")
	}

	// Should still allow for different IP
	err = rl.CheckIPRateLimit("192.168.1.2", 10.0, 20.0)
	if err != nil {
		t.Errorf("Expected no error for different IP, got %v", err)
	}
}

func BenchmarkTokenBucketAllow(b *testing.B) {
	tb := NewTokenBucket(1000000.0, 2000000.0)

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		tb.Allow(1.0)
	}
}

func BenchmarkRateLimiterCheck(b *testing.B) {
	rl := NewRateLimiter()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		_ = rl.CheckIPRateLimit("192.168.1.1", 1000000.0, 2000000.0)
	}
}

func BenchmarkRateLimiterCheckParallel(b *testing.B) {
	rl := NewRateLimiter()

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		i := 0
		for pb.Next() {
			ip := "192.168.1." + string(rune(i%255))
			_ = rl.CheckIPRateLimit(ip, 1000000.0, 2000000.0)
			i++
		}
	})
}

func BenchmarkRateLimiterMultiType(b *testing.B) {
	rl := NewRateLimiter()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		ip := "192.168.1." + string(rune(i%255))
		user := "user-" + string(rune(i%1000))
		endpoint := "/endpoint-" + string(rune(i%10))

		_ = rl.CheckIPRateLimit(ip, 1000.0, 2000.0)
		_ = rl.CheckUserRateLimit(user, 100.0, 200.0)
		_ = rl.CheckEndpointRateLimit(endpoint, 5000.0, 10000.0)
	}
}
