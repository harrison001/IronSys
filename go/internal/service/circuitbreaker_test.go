package service

import (
	"context"
	"errors"
	"testing"
	"time"
)

func TestCircuitBreakerClosed(t *testing.T) {
	cb := NewCircuitBreaker("test", 3, 1*time.Second, 2, 1*time.Second)

	// Should allow calls when closed
	err := cb.Call(context.Background(), func(ctx context.Context) error {
		return nil
	})

	if err != nil {
		t.Errorf("Expected no error, got %v", err)
	}

	if cb.state != StateClosed {
		t.Errorf("Expected state CLOSED, got %v", cb.state)
	}
}

func TestCircuitBreakerOpens(t *testing.T) {
	cb := NewCircuitBreaker("test", 3, 1*time.Second, 2, 1*time.Second)

	testErr := errors.New("test error")

	// Trigger failures to open circuit
	for i := 0; i < 3; i++ {
		_ = cb.Call(context.Background(), func(ctx context.Context) error {
			return testErr
		})
	}

	// Circuit should be open now
	if cb.state != StateOpen {
		t.Errorf("Expected state OPEN after %d failures, got %v", cb.failureThreshold, cb.state)
	}

	// Should reject calls when open
	err := cb.Call(context.Background(), func(ctx context.Context) error {
		return nil
	})

	if err != ErrCircuitBreakerOpen {
		t.Errorf("Expected ErrCircuitBreakerOpen, got %v", err)
	}
}

func TestCircuitBreakerHalfOpen(t *testing.T) {
	cb := NewCircuitBreaker("test", 2, 500*time.Millisecond, 2, 1*time.Second)

	testErr := errors.New("test error")

	// Open the circuit
	for i := 0; i < 2; i++ {
		_ = cb.Call(context.Background(), func(ctx context.Context) error {
			return testErr
		})
	}

	if cb.state != StateOpen {
		t.Errorf("Expected state OPEN, got %v", cb.state)
	}

	// Wait for recovery timeout
	time.Sleep(600 * time.Millisecond)

	// Should transition to half-open
	err := cb.Call(context.Background(), func(ctx context.Context) error {
		return nil
	})

	if err != nil {
		t.Errorf("Expected no error in half-open state, got %v", err)
	}

	if cb.state != StateHalfOpen {
		t.Errorf("Expected state HALF_OPEN, got %v", cb.state)
	}
}

func TestCircuitBreakerRecovers(t *testing.T) {
	cb := NewCircuitBreaker("test", 2, 500*time.Millisecond, 2, 1*time.Second)

	testErr := errors.New("test error")

	// Open the circuit
	for i := 0; i < 2; i++ {
		_ = cb.Call(context.Background(), func(ctx context.Context) error {
			return testErr
		})
	}

	// Wait for recovery timeout
	time.Sleep(600 * time.Millisecond)

	// Successful calls should close the circuit
	for i := 0; i < 2; i++ {
		err := cb.Call(context.Background(), func(ctx context.Context) error {
			return nil
		})
		if err != nil {
			t.Errorf("Expected no error, got %v", err)
		}
	}

	// Should be closed now
	if cb.state != StateClosed {
		t.Errorf("Expected state CLOSED after successful recovery, got %v", cb.state)
	}
}

func TestCircuitBreakerTimeout(t *testing.T) {
	cb := NewCircuitBreaker("test", 3, 1*time.Second, 2, 100*time.Millisecond)

	err := cb.Call(context.Background(), func(ctx context.Context) error {
		// Simulate slow operation
		time.Sleep(200 * time.Millisecond)
		return nil
	})

	if err != context.DeadlineExceeded {
		t.Errorf("Expected timeout error, got %v", err)
	}
}

func TestCircuitBreakerContextCancellation(t *testing.T) {
	cb := NewCircuitBreaker("test", 3, 1*time.Second, 2, 1*time.Second)

	ctx, cancel := context.WithCancel(context.Background())
	cancel() // Cancel immediately

	err := cb.Call(ctx, func(ctx context.Context) error {
		return nil
	})

	if err != context.Canceled {
		t.Errorf("Expected context canceled error, got %v", err)
	}
}

func TestCircuitBreakerMetrics(t *testing.T) {
	cb := NewCircuitBreaker("test-metrics", 3, 1*time.Second, 2, 1*time.Second)

	// Success
	_ = cb.Call(context.Background(), func(ctx context.Context) error {
		return nil
	})

	if cb.consecutiveSuccesses != 1 {
		t.Errorf("Expected 1 consecutive success, got %d", cb.consecutiveSuccesses)
	}

	// Failure
	_ = cb.Call(context.Background(), func(ctx context.Context) error {
		return errors.New("test error")
	})

	if cb.consecutiveFailures != 1 {
		t.Errorf("Expected 1 consecutive failure, got %d", cb.consecutiveFailures)
	}

	if cb.consecutiveSuccesses != 0 {
		t.Errorf("Expected consecutive successes to be reset, got %d", cb.consecutiveSuccesses)
	}
}

func BenchmarkCircuitBreakerCall(b *testing.B) {
	cb := NewCircuitBreaker("benchmark", 100, 10*time.Second, 10, 1*time.Second)

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		_ = cb.Call(context.Background(), func(ctx context.Context) error {
			return nil
		})
	}
}

func BenchmarkCircuitBreakerCallParallel(b *testing.B) {
	cb := NewCircuitBreaker("benchmark-parallel", 100, 10*time.Second, 10, 1*time.Second)

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			_ = cb.Call(context.Background(), func(ctx context.Context) error {
				return nil
			})
		}
	})
}
