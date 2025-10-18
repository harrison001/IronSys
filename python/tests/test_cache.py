"""
Tests for Cache Service
"""
import pytest
import json
from unittest.mock import AsyncMock, patch
from app.services.cache import CacheService


@pytest.mark.asyncio
async def test_cache_connect():
    """Test cache connection"""
    cache = CacheService()

    with patch('app.services.cache.redis.from_url') as mock_from_url:
        mock_client = AsyncMock()
        mock_client.ping = AsyncMock(return_value=True)
        mock_from_url.return_value = mock_client

        await cache.connect()

        assert cache.client is not None
        mock_client.ping.assert_called_once()


@pytest.mark.asyncio
async def test_cache_get_hit(mock_cache, sample_slot_data):
    """Test cache get with hit"""
    mock_cache.client.get = AsyncMock(return_value=json.dumps(sample_slot_data))

    result = await mock_cache.get("slot:123")

    assert result == sample_slot_data
    assert mock_cache._cache_hits == 1
    assert mock_cache._cache_misses == 0


@pytest.mark.asyncio
async def test_cache_get_miss(mock_cache):
    """Test cache get with miss"""
    mock_cache.client.get = AsyncMock(return_value=None)

    result = await mock_cache.get("slot:123")

    assert result is None
    assert mock_cache._cache_hits == 0
    assert mock_cache._cache_misses == 1


@pytest.mark.asyncio
async def test_cache_get_with_swr_fresh(mock_cache, sample_slot_data):
    """Test SWR with fresh data"""
    mock_cache.client.get = AsyncMock(return_value=json.dumps(sample_slot_data))

    result, is_stale = await mock_cache.get_with_swr("slot:123")

    assert result == sample_slot_data
    assert is_stale is False
    assert mock_cache._cache_hits == 1


@pytest.mark.asyncio
async def test_cache_get_with_swr_stale(mock_cache, sample_slot_data):
    """Test SWR with stale data"""
    async def mock_get_side_effect(key):
        if key.endswith(":stale"):
            return json.dumps(sample_slot_data)
        return None

    mock_cache.client.get = AsyncMock(side_effect=mock_get_side_effect)

    result, is_stale = await mock_cache.get_with_swr("slot:123")

    assert result == sample_slot_data
    assert is_stale is True
    assert mock_cache._swr_hits == 1


@pytest.mark.asyncio
async def test_cache_get_with_swr_miss(mock_cache):
    """Test SWR with complete miss"""
    mock_cache.client.get = AsyncMock(return_value=None)

    result, is_stale = await mock_cache.get_with_swr("slot:123")

    assert result is None
    assert is_stale is False
    assert mock_cache._cache_misses == 1


@pytest.mark.asyncio
async def test_cache_set(mock_cache, sample_slot_data):
    """Test cache set"""
    await mock_cache.set("slot:123", sample_slot_data, ttl=300, enable_swr=True)

    # Should set both fresh and stale keys
    assert mock_cache.client.setex.call_count == 2


@pytest.mark.asyncio
async def test_cache_set_without_swr(mock_cache, sample_slot_data):
    """Test cache set without SWR"""
    await mock_cache.set("slot:123", sample_slot_data, ttl=300, enable_swr=False)

    # Should only set fresh key
    assert mock_cache.client.setex.call_count == 1


@pytest.mark.asyncio
async def test_cache_delete(mock_cache):
    """Test cache delete"""
    await mock_cache.delete("slot:123")

    mock_cache.client.delete.assert_called_once()


@pytest.mark.asyncio
async def test_cache_increment(mock_cache):
    """Test cache increment"""
    mock_cache.client.incrby = AsyncMock(return_value=5)

    result = await mock_cache.increment("counter:123", 2)

    assert result == 5
    mock_cache.client.incrby.assert_called_once_with("counter:123", 2)


@pytest.mark.asyncio
async def test_cache_health_check_success(mock_cache):
    """Test successful health check"""
    mock_cache.client.ping = AsyncMock(return_value=True)

    result = await mock_cache.health_check()

    assert result is True


@pytest.mark.asyncio
async def test_cache_health_check_failure(mock_cache):
    """Test failed health check"""
    mock_cache.client.ping = AsyncMock(side_effect=Exception("Connection error"))

    result = await mock_cache.health_check()

    assert result is False


def test_cache_get_stats(mock_cache):
    """Test cache statistics"""
    mock_cache._cache_hits = 80
    mock_cache._cache_misses = 20
    mock_cache._swr_hits = 10

    stats = mock_cache.get_stats()

    assert stats["hits"] == 80
    assert stats["misses"] == 20
    assert stats["swr_hits"] == 10
    assert stats["hit_rate"] == 0.8
    assert stats["total_requests"] == 100
