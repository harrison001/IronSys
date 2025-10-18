"""
Redis cache service with SWR (Stale-While-Revalidate) support
Pillar 1: Parallel Reads (lock-free, cache-first)
"""
import redis.asyncio as redis
import json
import logging
from typing import Optional, Any, Dict
from datetime import datetime

from app.config.settings import settings

logger = logging.getLogger(__name__)


class CacheService:
    """Async Redis cache manager with SWR support"""

    def __init__(self):
        self.client: Optional[redis.Redis] = None
        self._cache_hits = 0
        self._cache_misses = 0
        self._swr_hits = 0

    async def connect(self):
        """Create Redis connection pool"""
        try:
            self.client = await redis.from_url(
                settings.redis_url,
                encoding="utf-8",
                decode_responses=True,
                max_connections=settings.redis_pool_max_connections,
            )
            logger.info(f"Redis connected: {settings.redis_url}")
            await self.client.ping()
        except Exception as e:
            logger.error(f"Failed to connect to Redis: {e}")
            raise

    async def disconnect(self):
        """Close Redis connection"""
        if self.client:
            await self.client.close()
            logger.info("Redis connection closed")

    async def get(self, key: str) -> Optional[Dict[str, Any]]:
        """
        Get value from cache
        Returns None if not found
        """
        try:
            value = await self.client.get(key)
            if value:
                self._cache_hits += 1
                return json.loads(value)
            else:
                self._cache_misses += 1
                return None
        except Exception as e:
            logger.error(f"Cache GET error for key {key}: {e}")
            return None

    async def get_with_swr(
        self, key: str
    ) -> tuple[Optional[Dict[str, Any]], bool]:
        """
        Get value with Stale-While-Revalidate support
        Returns (value, is_stale)

        Optimized with Redis Pipeline to reduce RTT
        """
        try:
            # Use pipeline to fetch both fresh and stale in one round trip
            pipe = self.client.pipeline()
            pipe.get(key)
            pipe.get(f"{key}:stale")
            results = await pipe.execute()

            fresh_value, stale_value = results[0], results[1]

            # Check fresh value first
            if fresh_value:
                self._cache_hits += 1
                return json.loads(fresh_value), False

            # Fall back to stale value
            if stale_value:
                self._swr_hits += 1
                logger.debug(f"SWR hit for key: {key}")
                return json.loads(stale_value), True

            # Complete miss
            self._cache_misses += 1
            return None, False

        except Exception as e:
            logger.error(f"Cache GET with SWR error for key {key}: {e}")
            return None, False

    async def set(
        self,
        key: str,
        value: Dict[str, Any],
        ttl: Optional[int] = None,
        enable_swr: bool = True,
    ):
        """
        Set value in cache with optional TTL
        If enable_swr, also sets a stale copy with longer TTL
        """
        try:
            ttl = ttl or settings.redis_cache_ttl
            json_value = json.dumps(value, default=str)

            # Set fresh value
            await self.client.setex(key, ttl, json_value)

            # Set stale copy for SWR
            if enable_swr:
                stale_key = f"{key}:stale"
                stale_ttl = ttl + settings.redis_swr_ttl
                await self.client.setex(stale_key, stale_ttl, json_value)

            logger.debug(f"Cache SET for key: {key} (TTL: {ttl}s)")

        except Exception as e:
            logger.error(f"Cache SET error for key {key}: {e}")

    async def delete(self, key: str):
        """Delete key from cache"""
        try:
            await self.client.delete(key, f"{key}:stale")
        except Exception as e:
            logger.error(f"Cache DELETE error for key {key}: {e}")

    async def increment(self, key: str, amount: int = 1) -> int:
        """Increment counter"""
        try:
            return await self.client.incrby(key, amount)
        except Exception as e:
            logger.error(f"Cache INCREMENT error for key {key}: {e}")
            return 0

    async def decrement(self, key: str, amount: int = 1) -> int:
        """Decrement counter"""
        try:
            return await self.client.decrby(key, amount)
        except Exception as e:
            logger.error(f"Cache DECREMENT error for key {key}: {e}")
            return 0

    async def health_check(self) -> bool:
        """Check Redis connectivity"""
        try:
            response = await self.client.ping()
            return response is True
        except Exception as e:
            logger.error(f"Redis health check failed: {e}")
            return False

    def get_stats(self) -> Dict[str, Any]:
        """Get cache statistics"""
        total = self._cache_hits + self._cache_misses
        hit_rate = (
            self._cache_hits / total if total > 0 else 0
        )

        return {
            "hits": self._cache_hits,
            "misses": self._cache_misses,
            "swr_hits": self._swr_hits,
            "hit_rate": hit_rate,
            "total_requests": total,
        }


# Global cache instance
cache = CacheService()
