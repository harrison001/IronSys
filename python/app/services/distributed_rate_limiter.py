"""
Distributed Rate Limiter using Redis
Token bucket algorithm with Redis for multi-instance deployments
"""
import asyncio
import logging
import time
from typing import Optional
import redis.asyncio as redis
from prometheus_client import Counter

logger = logging.getLogger(__name__)

# Metrics
DISTRIBUTED_RATE_LIMIT_HITS = Counter(
    "ironsys_distributed_rate_limit_hits_total",
    "Total distributed rate limit hits",
    ["endpoint"],
)
DISTRIBUTED_RATE_LIMIT_EXCEEDED = Counter(
    "ironsys_distributed_rate_limit_exceeded_total",
    "Total distributed rate limit exceeded",
    ["endpoint"],
)


class RateLimitExceeded(Exception):
    """Raised when rate limit is exceeded"""
    pass


class DistributedRateLimiter:
    """
    Distributed rate limiter using Redis

    Uses Redis for atomic operations to ensure rate limiting works
    across multiple application instances.

    Algorithm: Token Bucket with Redis
    - Tokens are stored in Redis with expiration
    - Atomic Lua script ensures thread-safety across instances
    """

    # Lua script for atomic token bucket check
    TOKEN_BUCKET_SCRIPT = """
    local key = KEYS[1]
    local rate = tonumber(ARGV[1])
    local capacity = tonumber(ARGV[2])
    local tokens_requested = tonumber(ARGV[3])
    local now = tonumber(ARGV[4])

    -- Get current bucket state
    local bucket = redis.call('HMGET', key, 'tokens', 'last_update')
    local tokens = tonumber(bucket[1]) or capacity
    local last_update = tonumber(bucket[2]) or now

    -- Calculate tokens to add based on time elapsed
    local elapsed = now - last_update
    tokens = math.min(capacity, tokens + elapsed * rate)

    -- Check if we have enough tokens
    if tokens >= tokens_requested then
        tokens = tokens - tokens_requested

        -- Update bucket
        redis.call('HMSET', key, 'tokens', tokens, 'last_update', now)
        redis.call('EXPIRE', key, math.ceil(capacity / rate) + 60)  -- Expire after idle time

        return {1, tokens}  -- Success, remaining tokens
    else
        -- Not enough tokens
        local wait_time = (tokens_requested - tokens) / rate
        return {0, wait_time}  -- Failure, wait time
    end
    """

    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client
        self._script_sha: Optional[str] = None

    async def _ensure_script_loaded(self):
        """Load Lua script into Redis if not already loaded"""
        if self._script_sha is None:
            try:
                self._script_sha = await self.redis.script_load(self.TOKEN_BUCKET_SCRIPT)
            except Exception as e:
                logger.error(f"Failed to load rate limiter script: {e}")
                raise

    async def check_rate_limit(
        self,
        key: str,
        rate: float,
        capacity: float,
        tokens: float = 1.0,
        raise_on_limit: bool = True,
    ) -> bool:
        """
        Check if request is within rate limit using Redis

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
        await self._ensure_script_loaded()

        try:
            # Execute Lua script atomically
            result = await self.redis.evalsha(
                self._script_sha,
                1,  # Number of keys
                key,
                rate,
                capacity,
                tokens,
                time.time(),
            )

            allowed = result[0] == 1

            if allowed:
                DISTRIBUTED_RATE_LIMIT_HITS.labels(endpoint=key).inc()
                return True
            else:
                DISTRIBUTED_RATE_LIMIT_EXCEEDED.labels(endpoint=key).inc()

                if raise_on_limit:
                    wait_time = result[1]
                    raise RateLimitExceeded(
                        f"Rate limit exceeded for '{key}'. "
                        f"Retry after {wait_time:.2f} seconds."
                    )

                return False

        except redis.exceptions.NoScriptError:
            # Script not found, reload it
            self._script_sha = None
            return await self.check_rate_limit(key, rate, capacity, tokens, raise_on_limit)

        except RateLimitExceeded:
            raise

        except Exception as e:
            logger.error(f"Distributed rate limiter error for key {key}: {e}")
            # On error, allow the request (fail open)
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
        key = f"distributed:ip:{ip}"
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
        key = f"distributed:user:{user_id}"
        return await self.check_rate_limit(key, rate, capacity)

    async def check_endpoint_rate_limit(
        self, endpoint: str, rate: float = 1000.0, capacity: float = 2000.0
    ) -> bool:
        """
        Check endpoint-based rate limit (global across all instances)

        Args:
            endpoint: Endpoint path
            rate: Requests per second (default: 1000)
            capacity: Burst capacity (default: 2000)

        Returns:
            True if within limit

        Raises:
            RateLimitExceeded: If limit exceeded
        """
        key = f"distributed:endpoint:{endpoint}"
        return await self.check_rate_limit(key, rate, capacity)

    async def get_remaining_tokens(self, key: str) -> Optional[float]:
        """
        Get remaining tokens for a key

        Args:
            key: Rate limit key

        Returns:
            Remaining tokens, or None if key doesn't exist
        """
        try:
            bucket = await self.redis.hmget(key, "tokens")
            if bucket and bucket[0]:
                return float(bucket[0])
            return None
        except Exception as e:
            logger.error(f"Failed to get remaining tokens for {key}: {e}")
            return None

    async def reset_limit(self, key: str):
        """
        Reset rate limit for a key

        Args:
            key: Rate limit key to reset
        """
        try:
            await self.redis.delete(key)
        except Exception as e:
            logger.error(f"Failed to reset limit for {key}: {e}")


# Factory function to create distributed rate limiter
async def create_distributed_rate_limiter(redis_url: str) -> DistributedRateLimiter:
    """
    Create a distributed rate limiter with Redis connection

    Args:
        redis_url: Redis connection URL

    Returns:
        DistributedRateLimiter instance
    """
    redis_client = await redis.from_url(
        redis_url,
        encoding="utf-8",
        decode_responses=True,
    )

    return DistributedRateLimiter(redis_client)
