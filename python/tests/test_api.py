"""
Tests for API endpoints
"""
import pytest
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, patch
import uuid

from app.api.main import app


@pytest.fixture
def client():
    """Create test client"""
    return TestClient(app)


def test_root_endpoint(client):
    """Test root endpoint"""
    response = client.get("/")

    assert response.status_code == 200
    data = response.json()
    assert data["service"] == "IronSys API"
    assert "endpoints" in data


@patch('app.api.main.db.health_check')
@patch('app.api.main.cache.health_check')
@patch('app.api.main.producer.health_check')
@pytest.mark.asyncio
async def test_health_check_all_healthy(mock_producer_health, mock_cache_health, mock_db_health, client):
    """Test health check when all services are healthy"""
    mock_db_health.return_value = True
    mock_cache_health.return_value = True
    mock_producer_health.return_value = True

    response = client.get("/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["services"]["database"] == "healthy"
    assert data["services"]["cache"] == "healthy"
    assert data["services"]["producer"] == "healthy"


@patch('app.api.main.db.health_check')
@patch('app.api.main.cache.health_check')
@patch('app.api.main.producer.health_check')
@pytest.mark.asyncio
async def test_health_check_degraded(mock_producer_health, mock_cache_health, mock_db_health, client):
    """Test health check when one service is down"""
    mock_db_health.return_value = True
    mock_cache_health.return_value = False
    mock_producer_health.return_value = True

    response = client.get("/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "degraded"
    assert data["services"]["cache"] == "unhealthy"


@patch('app.api.main.producer.send_reservation')
@pytest.mark.asyncio
async def test_reserve_slot_success(mock_send, client):
    """Test successful slot reservation"""
    mock_send.return_value = {
        "topic": "reservations",
        "partition": 2,
        "offset": 100,
        "timestamp": 1234567890
    }

    payload = {
        "slot_id": "11111111-1111-1111-1111-111111111111",
        "user_id": "22222222-2222-2222-2222-222222222222",
        "metadata": {}
    }

    response = client.post("/reserve", json=payload)

    assert response.status_code == 202
    data = response.json()
    assert data["status"] == "pending"
    assert data["slot_id"] == payload["slot_id"]
    assert data["user_id"] == payload["user_id"]
    assert "message" in data


@patch('app.api.main.producer.send_reservation')
@pytest.mark.asyncio
async def test_reserve_slot_with_idempotency_key(mock_send, client):
    """Test reservation with custom idempotency key"""
    mock_send.return_value = {
        "topic": "reservations",
        "partition": 2,
        "offset": 100,
        "timestamp": 1234567890
    }

    payload = {
        "slot_id": "11111111-1111-1111-1111-111111111111",
        "user_id": "22222222-2222-2222-2222-222222222222",
    }

    headers = {"Idempotency-Key": "custom-key-123"}

    response = client.post("/reserve", json=payload, headers=headers)

    assert response.status_code == 202
    mock_send.assert_called_once()


@patch('app.api.main.cache.get_with_swr')
@pytest.mark.asyncio
async def test_get_slot_from_cache(mock_get_swr, client, sample_slot_data):
    """Test getting slot from cache"""
    mock_get_swr.return_value = (sample_slot_data, False)

    response = client.get(f"/slots/{sample_slot_data['id']}")

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == sample_slot_data["id"]
    assert data["from_cache"] is True
    assert data["stale"] is False


@patch('app.api.main.cache.get_with_swr')
@patch('app.api.main.cache.set')
@patch('app.api.main.db.fetchrow')
@pytest.mark.asyncio
async def test_get_slot_cache_miss(mock_fetchrow, mock_cache_set, mock_get_swr, client):
    """Test getting slot with cache miss"""
    mock_get_swr.return_value = (None, False)

    slot_id = "11111111-1111-1111-1111-111111111111"
    mock_fetchrow.return_value = {
        "id": uuid.UUID(slot_id),
        "name": "Morning Slot",
        "start_time": "2025-01-02T08:00:00",
        "end_time": "2025-01-02T10:00:00",
        "capacity": 100,
        "reserved_count": 45,
        "created_at": "2025-01-01T00:00:00",
        "updated_at": "2025-01-01T00:00:00",
    }

    response = client.get(f"/slots/{slot_id}")

    assert response.status_code == 200
    data = response.json()
    assert data["from_cache"] is False
    assert data["available"] == 55
    mock_cache_set.assert_called_once()


@patch('app.api.main.cache.get_with_swr')
@patch('app.api.main.db.fetchrow')
@pytest.mark.asyncio
async def test_get_slot_not_found(mock_fetchrow, mock_get_swr, client):
    """Test getting non-existent slot"""
    mock_get_swr.return_value = (None, False)
    mock_fetchrow.return_value = None

    response = client.get("/slots/99999999-9999-9999-9999-999999999999")

    assert response.status_code == 404
    data = response.json()
    assert "not found" in data["detail"].lower()


def test_metrics_endpoint(client):
    """Test metrics endpoint"""
    response = client.get("/metrics")

    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]
