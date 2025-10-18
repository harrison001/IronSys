"""
Rate Limiter Implementation
Token bucket algorithm for API rate limiting
"""
import asyncio
import time
import logging
from typing import Optional
from collections import defaultdict
from prometheus_client import Counter

logger = logging.getLogger(__name__)

# Metrics
RATE_LIMIT_HITS = Counter(
    "ironsys_rate_limit_hits_total",
    "Total rate limit hits",
    ["endpoint"],
)
RATE_LIMIT_EXCEEDED = Counter(
    "ironsys_rate_limit_exceeded_total",
    "Total rate limit exceeded",
    ["endpoint"],
)


class RateLimitExceeded(Exception):
    """Raised when rate limit is exceeded"""

    pass


class TokenBucket:
    """
    Token bucket rate limiter

    Args:
        rate: Tokens per second
        capacity: Maximum tokens in bucket
    """

    def __init__(self, rate: float, capacity: float):
        self.rate = rate  # tokens per second
        self.capacity = capacity  # max tokens
        self.tokens = capacity  # current tokens
        self.last_update = time.time()
        self._lock = asyncio.Lock()

    async def consume(self, tokens: float = 1.0) -> bool:
        """
        Try to consume tokens

        Args:
            tokens: Number of tokens to consume

        Returns:
            True if tokens consumed, False if insufficient tokens
        """
        async with self._lock:
            now = time.time()

            # Refill tokens based on time elapsed
            elapsed = now - self.last_update
            self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
            self.last_update = now

            # Check if we have enough tokens
            if self.tokens >= tokens:
                self.tokens -= tokens
                return True

            return False

    def get_wait_time(self, tokens: float = 1.0) -> float:
        """
        Calculate how long to wait for tokens to be available

        Args:
            tokens: Number of tokens needed

        Returns:
            Wait time in seconds
        """
        if self.tokens >= tokens:
            return 0.0

        tokens_needed = tokens - self.tokens
        return tokens_needed / self.rate


class RateLimiter:
    """
    Rate limiter with multiple buckets per key

    Supports:
    - Per-IP rate limiting
    - Per-user rate limiting
    - Per-endpoint rate limiting
    """

    def __init__(self):
        self.buckets: dict[str, TokenBucket] = {}
        self._cleanup_task: Optional[asyncio.Task] = None

    def start_cleanup(self, interval: int = 300):
        """Start background cleanup task"""
        if self._cleanup_task is None:
            self._cleanup_task = asyncio.create_task(self._cleanup_old_buckets(interval))

    async def _cleanup_old_buckets(self, interval: int):
        """Remove old unused buckets"""
        while True:
            await asyncio.sleep(interval)
            now = time.time()

            # Remove buckets not used in last 10 minutes
            old_keys = [
                key
                for key, bucket in self.buckets.items()
                if (now - bucket.last_update) > 600
            ]

            for key in old_keys:
                del self.buckets[key]

            if old_keys:
                logger.info(f"Cleaned up {len(old_keys)} old rate limiter buckets")

    def get_bucket(self, key: str, rate: float, capacity: float) -> TokenBucket:
        """Get or create bucket for key"""
        if key not in self.buckets:
            self.buckets[key] = TokenBucket(rate, capacity)
        return self.buckets[key]

    async def check_rate_limit(
        self,
        key: str,
        rate: float,
        capacity: float,
        tokens: float = 1.0,
        raise_on_limit: bool = True,
    ) -> bool:
        """
        Check if request is within rate limit

        Args:
            key: Unique key (e.g., user_id, ip_address)
            rate: Tokens per second
            capacity: Maximum burst capacity
            tokens: Tokens to consume
            raise_on_limit: Raise exception if limit exceeded

        Returns:
            True if within limit, False if exceeded

        Raises:
            RateLimitExceeded: If raise_on_limit=True and limit exceeded
        """
        bucket = self.get_bucket(key, rate, capacity)

        allowed = await bucket.consume(tokens)

        if not allowed:
            RATE_LIMIT_EXCEEDED.labels(endpoint=key).inc()

            if raise_on_limit:
                wait_time = bucket.get_wait_time(tokens)
                raise RateLimitExceeded(
                    f"Rate limit exceeded for '{key}'. "
                    f"Retry after {wait_time:.2f} seconds."
                )

            return False

        RATE_LIMIT_HITS.labels(endpoint=key).inc()
        return True

    async def check_ip_rate_limit(
        self, ip: str, rate: float = 100.0, capacity: float = 200.0
    ) -> bool:
        """
        Check IP-based rate limit

        Args:
            ip: Client IP address
            rate: Requests per second (default: 100)
            capacity: Burst capacity (default: 200)

        Returns:
            True if within limit

        Raises:
            RateLimitExceeded: If limit exceeded
        """
        key = f"ip:{ip}"
        return await self.check_rate_limit(key, rate, capacity)

    async def check_user_rate_limit(
        self, user_id: str, rate: float = 50.0, capacity: float = 100.0
    ) -> bool:
        """
        Check user-based rate limit

        Args:
            user_id: User ID
            rate: Requests per second (default: 50)
            capacity: Burst capacity (default: 100)

        Returns:
            True if within limit

        Raises:
            RateLimitExceeded: If limit exceeded
        """
        key = f"user:{user_id}"
        return await self.check_rate_limit(key, rate, capacity)

    async def check_endpoint_rate_limit(
        self, endpoint: str, rate: float = 1000.0, capacity: float = 2000.0
    ) -> bool:
        """
        Check endpoint-based rate limit (global)

        Args:
            endpoint: Endpoint path
            rate: Requests per second (default: 1000)
            capacity: Burst capacity (default: 2000)

        Returns:
            True if within limit

        Raises:
            RateLimitExceeded: If limit exceeded
        """
        key = f"endpoint:{endpoint}"
        return await self.check_rate_limit(key, rate, capacity)

    def get_stats(self) -> dict:
        """Get rate limiter statistics"""
        return {
            "total_buckets": len(self.buckets),
            "buckets": {
                key: {
                    "tokens": bucket.tokens,
                    "capacity": bucket.capacity,
                    "rate": bucket.rate,
                }
                for key, bucket in list(self.buckets.items())[:10]  # First 10
            },
        }


# Global rate limiter instance
rate_limiter = RateLimiter()
