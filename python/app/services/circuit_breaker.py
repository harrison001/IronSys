"""
Circuit Breaker Implementation
Protects against cascading failures in distributed systems
"""
import asyncio
import logging
import time
from enum import Enum
from typing import Callable, Any, Optional
from functools import wraps
from prometheus_client import Counter, Gauge

logger = logging.getLogger(__name__)

# Metrics
CIRCUIT_BREAKER_STATE = Gauge(
    "ironsys_circuit_breaker_state",
    "Circuit breaker state (0=closed, 1=open, 2=half_open)",
    ["service"],
)
CIRCUIT_BREAKER_FAILURES = Counter(
    "ironsys_circuit_breaker_failures_total",
    "Total circuit breaker failures",
    ["service"],
)
CIRCUIT_BREAKER_SUCCESSES = Counter(
    "ironsys_circuit_breaker_successes_total",
    "Total circuit breaker successes",
    ["service"],
)
CIRCUIT_BREAKER_OPENS = Counter(
    "ironsys_circuit_breaker_opens_total",
    "Total times circuit breaker opened",
    ["service"],
)


class CircuitState(Enum):
    """Circuit breaker states"""

    CLOSED = 0  # Normal operation
    OPEN = 1  # Failing, reject requests
    HALF_OPEN = 2  # Testing if service recovered


class CircuitBreakerError(Exception):
    """Raised when circuit breaker is open"""

    pass


class CircuitBreaker:
    """
    Circuit Breaker pattern implementation

    States:
    - CLOSED: Normal operation, requests pass through
    - OPEN: Too many failures, reject requests immediately
    - HALF_OPEN: After timeout, allow limited requests to test recovery

    Args:
        failure_threshold: Number of failures before opening circuit
        recovery_timeout: Seconds to wait before trying half-open
        success_threshold: Number of successes in half-open to close circuit
        timeout: Request timeout in seconds
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        success_threshold: int = 2,
        timeout: float = 10.0,
    ):
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.success_threshold = success_threshold
        self.timeout = timeout

        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.success_count = 0
        self.last_failure_time: Optional[float] = None

        # Initialize metrics
        CIRCUIT_BREAKER_STATE.labels(service=name).set(CircuitState.CLOSED.value)

    def _should_attempt_reset(self) -> bool:
        """Check if we should attempt to reset the circuit"""
        if self.state != CircuitState.OPEN:
            return False

        if self.last_failure_time is None:
            return True

        return (time.time() - self.last_failure_time) >= self.recovery_timeout

    def _record_success(self):
        """Record successful operation"""
        CIRCUIT_BREAKER_SUCCESSES.labels(service=self.name).inc()

        if self.state == CircuitState.HALF_OPEN:
            self.success_count += 1
            if self.success_count >= self.success_threshold:
                self._close_circuit()
        elif self.state == CircuitState.CLOSED:
            # Reset failure count on success
            self.failure_count = 0

    def _record_failure(self):
        """Record failed operation"""
        CIRCUIT_BREAKER_FAILURES.labels(service=self.name).inc()

        self.failure_count += 1
        self.last_failure_time = time.time()

        if self.state == CircuitState.HALF_OPEN:
            self._open_circuit()
        elif self.state == CircuitState.CLOSED:
            if self.failure_count >= self.failure_threshold:
                self._open_circuit()

    def _open_circuit(self):
        """Open the circuit breaker"""
        logger.warning(
            f"Circuit breaker '{self.name}' OPENED after {self.failure_count} failures"
        )
        self.state = CircuitState.OPEN
        self.success_count = 0
        CIRCUIT_BREAKER_STATE.labels(service=self.name).set(CircuitState.OPEN.value)
        CIRCUIT_BREAKER_OPENS.labels(service=self.name).inc()

    def _close_circuit(self):
        """Close the circuit breaker"""
        logger.info(
            f"Circuit breaker '{self.name}' CLOSED after {self.success_count} successes"
        )
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.success_count = 0
        CIRCUIT_BREAKER_STATE.labels(service=self.name).set(CircuitState.CLOSED.value)

    def _half_open_circuit(self):
        """Set circuit to half-open state"""
        logger.info(f"Circuit breaker '{self.name}' entering HALF_OPEN state")
        self.state = CircuitState.HALF_OPEN
        self.success_count = 0
        self.failure_count = 0
        CIRCUIT_BREAKER_STATE.labels(service=self.name).set(
            CircuitState.HALF_OPEN.value
        )

    async def call(self, func: Callable, *args, **kwargs) -> Any:
        """
        Execute function with circuit breaker protection

        Args:
            func: Async function to execute
            *args, **kwargs: Arguments to pass to func

        Returns:
            Result of func

        Raises:
            CircuitBreakerError: If circuit is open
            TimeoutError: If operation times out
        """
        # Check if we should attempt reset
        if self._should_attempt_reset():
            self._half_open_circuit()

        # Reject request if circuit is open
        if self.state == CircuitState.OPEN:
            raise CircuitBreakerError(
                f"Circuit breaker '{self.name}' is OPEN. Service unavailable."
            )

        try:
            # Execute with timeout
            result = await asyncio.wait_for(func(*args, **kwargs), timeout=self.timeout)
            self._record_success()
            return result

        except asyncio.TimeoutError:
            logger.error(f"Circuit breaker '{self.name}': Operation timed out")
            self._record_failure()
            raise

        except Exception as e:
            logger.error(f"Circuit breaker '{self.name}': Operation failed: {e}")
            self._record_failure()
            raise

    def __call__(self, func: Callable) -> Callable:
        """
        Decorator usage

        @circuit_breaker
        async def my_function():
            ...
        """

        @wraps(func)
        async def wrapper(*args, **kwargs):
            return await self.call(func, *args, **kwargs)

        return wrapper

    @property
    def is_closed(self) -> bool:
        """Check if circuit is closed"""
        return self.state == CircuitState.CLOSED

    @property
    def is_open(self) -> bool:
        """Check if circuit is open"""
        return self.state == CircuitState.OPEN

    @property
    def is_half_open(self) -> bool:
        """Check if circuit is half-open"""
        return self.state == CircuitState.HALF_OPEN

    def get_state(self) -> dict:
        """Get current circuit breaker state"""
        return {
            "name": self.name,
            "state": self.state.name,
            "failure_count": self.failure_count,
            "success_count": self.success_count,
            "failure_threshold": self.failure_threshold,
            "success_threshold": self.success_threshold,
            "last_failure_time": self.last_failure_time,
        }
