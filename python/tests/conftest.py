"""
Pytest configuration and fixtures
"""
import asyncio
import pytest
import pytest_asyncio
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock
import uuid

from app.services.cache import CacheService
from app.services.database import DatabaseService
from app.services.producer import ProducerService


@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests"""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture
async def mock_cache() -> AsyncGenerator[CacheService, None]:
    """Mock cache service"""
    cache = CacheService()
    cache.client = AsyncMock()
    cache.client.ping = AsyncMock(return_value=True)
    cache.client.get = AsyncMock(return_value=None)
    cache.client.setex = AsyncMock()
    cache.client.delete = AsyncMock()
    cache.client.incrby = AsyncMock(return_value=1)
    cache.client.decrby = AsyncMock(return_value=0)
    yield cache


@pytest_asyncio.fixture
async def mock_database() -> AsyncGenerator[DatabaseService, None]:
    """Mock database service"""
    db = DatabaseService()
    db.pool = AsyncMock()
    db.pool.acquire = AsyncMock()
    yield db


@pytest_asyncio.fixture
async def mock_producer() -> AsyncGenerator[ProducerService, None]:
    """Mock Kafka producer"""
    producer = ProducerService()
    producer.producer = AsyncMock()
    producer.producer._closed = False
    yield producer


@pytest.fixture
def sample_slot_id() -> str:
    """Generate sample slot ID"""
    return "11111111-1111-1111-1111-111111111111"


@pytest.fixture
def sample_user_id() -> str:
    """Generate sample user ID"""
    return str(uuid.uuid4())


@pytest.fixture
def sample_slot_data() -> dict:
    """Sample slot data"""
    return {
        "id": "11111111-1111-1111-1111-111111111111",
        "name": "Morning Slot",
        "start_time": "2025-01-02T08:00:00",
        "end_time": "2025-01-02T10:00:00",
        "capacity": 100,
        "reserved_count": 45,
        "available": 55,
        "created_at": "2025-01-01T00:00:00",
        "updated_at": "2025-01-01T00:00:00",
    }


@pytest.fixture
def sample_reservation_message() -> dict:
    """Sample reservation message"""
    return {
        "slot_id": "11111111-1111-1111-1111-111111111111",
        "user_id": "22222222-2222-2222-2222-222222222222",
        "idempotency_key": "test-key-123",
        "metadata": {},
    }
