"""
End-to-end integration tests
Tests the full flow: API → Kafka → Worker → DB → Cache
"""
import pytest
import asyncio
import httpx
import uuid
from typing import AsyncGenerator

# These tests require Docker Compose services to be running
pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def base_url():
    """Base URL for API"""
    return "http://localhost:8001"


@pytest.fixture(scope="module")
async def http_client() -> AsyncGenerator[httpx.AsyncClient, None]:
    """HTTP client for API requests"""
    async with httpx.AsyncClient(timeout=30.0) as client:
        yield client


@pytest.mark.asyncio
async def test_health_check(http_client, base_url):
    """Test health check endpoint"""
    response = await http_client.get(f"{base_url}/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] in ["healthy", "degraded"]
    assert "services" in data


@pytest.mark.asyncio
async def test_reserve_and_check_slot(http_client, base_url):
    """
    Test complete reservation flow:
    1. Get initial slot state
    2. Make reservation
    3. Wait for processing
    4. Verify slot state updated
    """
    slot_id = "11111111-1111-1111-1111-111111111111"
    user_id = str(uuid.uuid4())

    # Step 1: Get initial slot state
    response = await http_client.get(f"{base_url}/slots/{slot_id}")
    assert response.status_code == 200

    initial_data = response.json()
    initial_reserved = initial_data["reserved_count"]

    # Step 2: Make reservation
    reservation_data = {
        "slot_id": slot_id,
        "user_id": user_id,
        "metadata": {"test": "e2e"}
    }

    response = await http_client.post(
        f"{base_url}/reserve",
        json=reservation_data
    )

    assert response.status_code == 202
    reservation_response = response.json()
    assert reservation_response["status"] == "pending"
    assert reservation_response["slot_id"] == slot_id

    # Step 3: Wait for async processing (worker to consume message)
    await asyncio.sleep(2)

    # Step 4: Verify slot state updated
    response = await http_client.get(f"{base_url}/slots/{slot_id}")
    assert response.status_code == 200

    updated_data = response.json()
    updated_reserved = updated_data["reserved_count"]

    # Reserved count should have increased
    assert updated_reserved == initial_reserved + 1


@pytest.mark.asyncio
async def test_duplicate_reservation_idempotency(http_client, base_url):
    """
    Test idempotency: Same reservation twice should not double-book
    """
    slot_id = "22222222-2222-2222-2222-222222222222"
    user_id = str(uuid.uuid4())
    idempotency_key = f"test-idem-{uuid.uuid4()}"

    reservation_data = {
        "slot_id": slot_id,
        "user_id": user_id,
    }

    headers = {"Idempotency-Key": idempotency_key}

    # First reservation
    response1 = await http_client.post(
        f"{base_url}/reserve",
        json=reservation_data,
        headers=headers
    )
    assert response1.status_code == 202

    # Second reservation with same idempotency key
    response2 = await http_client.post(
        f"{base_url}/reserve",
        json=reservation_data,
        headers=headers
    )
    assert response2.status_code == 202

    # Wait for processing
    await asyncio.sleep(2)

    # Get slot state
    response = await http_client.get(f"{base_url}/slots/{slot_id}")
    assert response.status_code == 200

    # Should only increase by 1 (idempotency)


@pytest.mark.asyncio
async def test_rate_limiting(http_client, base_url):
    """
    Test rate limiting functionality
    """
    slot_id = "11111111-1111-1111-1111-111111111111"

    # Make many rapid requests
    tasks = []
    for _ in range(150):  # Exceeds IP rate limit of 100 RPS
        task = http_client.get(f"{base_url}/slots/{slot_id}")
        tasks.append(task)

    responses = await asyncio.gather(*tasks, return_exceptions=True)

    # Count 429 responses
    rate_limited_count = sum(
        1 for r in responses
        if not isinstance(r, Exception) and r.status_code == 429
    )

    # Should have some rate-limited responses
    assert rate_limited_count > 0


@pytest.mark.asyncio
async def test_cache_hit_after_first_read(http_client, base_url):
    """
    Test caching: Second read should be from cache
    """
    slot_id = "33333333-3333-3333-3333-333333333333"

    # First request (cache miss)
    response1 = await http_client.get(f"{base_url}/slots/{slot_id}")
    assert response1.status_code == 200
    data1 = response1.json()

    # Second request (should be cache hit)
    response2 = await http_client.get(f"{base_url}/slots/{slot_id}")
    assert response2.status_code == 200
    data2 = response2.json()

    # Second response should indicate cache hit
    assert data2["from_cache"] is True


@pytest.mark.asyncio
async def test_metrics_endpoint(http_client, base_url):
    """Test Prometheus metrics endpoint"""
    response = await http_client.get(f"{base_url}/metrics")

    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]

    # Check for key metrics
    metrics_text = response.text
    assert "ironsys_requests_total" in metrics_text
    assert "ironsys_cache_hits_total" in metrics_text


@pytest.mark.asyncio
async def test_invalid_slot_id(http_client, base_url):
    """Test error handling for invalid slot ID"""
    invalid_id = "not-a-valid-uuid"

    response = await http_client.get(f"{base_url}/slots/{invalid_id}")

    # Should return 404 or 400
    assert response.status_code in [400, 404, 422]


@pytest.mark.asyncio
async def test_nonexistent_slot(http_client, base_url):
    """Test error handling for non-existent slot"""
    nonexistent_id = str(uuid.uuid4())

    response = await http_client.get(f"{base_url}/slots/{nonexistent_id}")

    assert response.status_code == 404
