package service

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promauto"
)

// CircuitState represents the state of the circuit breaker
type CircuitState int

const (
	// StateClosed allows all requests through
	StateClosed CircuitState = iota
	// StateOpen rejects all requests
	StateOpen
	// StateHalfOpen allows limited requests to test recovery
	StateHalfOpen
)

var (
	circuitBreakerState = promauto.NewGaugeVec(
		prometheus.GaugeOpts{
			Name: "ironsys_circuit_breaker_state",
			Help: "Circuit breaker state (0=closed, 1=open, 2=half_open)",
		},
		[]string{"service"},
	)

	circuitBreakerFailures = promauto.NewCounterVec(
		prometheus.CounterOpts{
			Name: "ironsys_circuit_breaker_failures_total",
			Help: "Total circuit breaker failures",
		},
		[]string{"service"},
	)

	circuitBreakerSuccesses = promauto.NewCounterVec(
		prometheus.CounterOpts{
			Name: "ironsys_circuit_breaker_successes_total",
			Help: "Total circuit breaker successes",
		},
		[]string{"service"},
	)

	circuitBreakerOpens = promauto.NewCounterVec(
		prometheus.CounterOpts{
			Name: "ironsys_circuit_breaker_opens_total",
			Help: "Total times circuit breaker opened",
		},
		[]string{"service"},
	)
)

// CircuitBreakerError is returned when circuit is open
var ErrCircuitBreakerOpen = errors.New("circuit breaker is open")

// CircuitBreaker implements the circuit breaker pattern
type CircuitBreaker struct {
	name             string
	failureThreshold int
	recoveryTimeout  time.Duration
	successThreshold int
	timeout          time.Duration

	state            CircuitState
	failureCount     int
	successCount     int
	lastFailureTime  time.Time
	mu               sync.RWMutex
}

// NewCircuitBreaker creates a new circuit breaker
func NewCircuitBreaker(name string, failureThreshold int, recoveryTimeout time.Duration, successThreshold int, timeout time.Duration) *CircuitBreaker {
	cb := &CircuitBreaker{
		name:             name,
		failureThreshold: failureThreshold,
		recoveryTimeout:  recoveryTimeout,
		successThreshold: successThreshold,
		timeout:          timeout,
		state:            StateClosed,
	}

	circuitBreakerState.WithLabelValues(name).Set(float64(StateClosed))
	return cb
}

// Call executes the function with circuit breaker protection
func (cb *CircuitBreaker) Call(ctx context.Context, fn func(context.Context) error) error {
	cb.mu.Lock()

	// Check if we should attempt reset
	if cb.shouldAttemptReset() {
		cb.halfOpenCircuit()
	}

	// Reject if circuit is open
	if cb.state == StateOpen {
		cb.mu.Unlock()
		return ErrCircuitBreakerOpen
	}

	cb.mu.Unlock()

	// Execute with timeout
	timeoutCtx, cancel := context.WithTimeout(ctx, cb.timeout)
	defer cancel()

	errChan := make(chan error, 1)
	go func() {
		errChan <- fn(timeoutCtx)
	}()

	select {
	case err := <-errChan:
		if err != nil {
			cb.recordFailure()
			return err
		}
		cb.recordSuccess()
		return nil
	case <-timeoutCtx.Done():
		cb.recordFailure()
		return fmt.Errorf("circuit breaker timeout: %w", timeoutCtx.Err())
	}
}

// shouldAttemptReset checks if we should try to reset the circuit
func (cb *CircuitBreaker) shouldAttemptReset() bool {
	if cb.state != StateOpen {
		return false
	}

	if cb.lastFailureTime.IsZero() {
		return true
	}

	return time.Since(cb.lastFailureTime) >= cb.recoveryTimeout
}

// recordSuccess records a successful operation
func (cb *CircuitBreaker) recordSuccess() {
	cb.mu.Lock()
	defer cb.mu.Unlock()

	circuitBreakerSuccesses.WithLabelValues(cb.name).Inc()

	if cb.state == StateHalfOpen {
		cb.successCount++
		if cb.successCount >= cb.successThreshold {
			cb.closeCircuit()
		}
	} else if cb.state == StateClosed {
		cb.failureCount = 0
	}
}

// recordFailure records a failed operation
func (cb *CircuitBreaker) recordFailure() {
	cb.mu.Lock()
	defer cb.mu.Unlock()

	circuitBreakerFailures.WithLabelValues(cb.name).Inc()

	cb.failureCount++
	cb.lastFailureTime = time.Now()

	if cb.state == StateHalfOpen {
		cb.openCircuit()
	} else if cb.state == StateClosed && cb.failureCount >= cb.failureThreshold {
		cb.openCircuit()
	}
}

// openCircuit transitions to open state
func (cb *CircuitBreaker) openCircuit() {
	cb.state = StateOpen
	cb.successCount = 0
	circuitBreakerState.WithLabelValues(cb.name).Set(float64(StateOpen))
	circuitBreakerOpens.WithLabelValues(cb.name).Inc()
}

// closeCircuit transitions to closed state
func (cb *CircuitBreaker) closeCircuit() {
	cb.state = StateClosed
	cb.failureCount = 0
	cb.successCount = 0
	circuitBreakerState.WithLabelValues(cb.name).Set(float64(StateClosed))
}

// halfOpenCircuit transitions to half-open state
func (cb *CircuitBreaker) halfOpenCircuit() {
	cb.state = StateHalfOpen
	cb.successCount = 0
	cb.failureCount = 0
	circuitBreakerState.WithLabelValues(cb.name).Set(float64(StateHalfOpen))
}

// GetState returns the current state
func (cb *CircuitBreaker) GetState() CircuitState {
	cb.mu.RLock()
	defer cb.mu.RUnlock()
	return cb.state
}

// GetStats returns circuit breaker statistics
func (cb *CircuitBreaker) GetStats() map[string]interface{} {
	cb.mu.RLock()
	defer cb.mu.RUnlock()

	return map[string]interface{}{
		"name":              cb.name,
		"state":             cb.state,
		"failure_count":     cb.failureCount,
		"success_count":     cb.successCount,
		"failure_threshold": cb.failureThreshold,
		"success_threshold": cb.successThreshold,
		"last_failure_time": cb.lastFailureTime,
	}
}
