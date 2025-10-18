"""
Tests for Kafka Producer Service
"""
import pytest
from unittest.mock import AsyncMock, MagicMock
from app.services.producer import ProducerService


@pytest.mark.asyncio
async def test_producer_partition_key():
    """Test partition key generation"""
    producer = ProducerService()

    key = producer._get_partition_key("slot-123")

    assert key == "slot:slot-123"


@pytest.mark.asyncio
async def test_producer_send_reservation(mock_producer, sample_slot_id, sample_user_id):
    """Test sending reservation message"""
    mock_metadata = MagicMock()
    mock_metadata.topic = "reservations"
    mock_metadata.partition = 3
    mock_metadata.offset = 12345
    mock_metadata.timestamp = 1234567890

    mock_producer.producer.send = AsyncMock(return_value=mock_metadata)

    result = await mock_producer.send_reservation(
        slot_id=sample_slot_id,
        user_id=sample_user_id,
        idempotency_key="test-key",
        metadata={"foo": "bar"}
    )

    assert result["topic"] == "reservations"
    assert result["partition"] == 3
    assert result["offset"] == 12345
    mock_producer.producer.send.assert_called_once()


@pytest.mark.asyncio
async def test_producer_send_reservation_failure(mock_producer, sample_slot_id, sample_user_id):
    """Test sending reservation with failure"""
    mock_producer.producer.send = AsyncMock(side_effect=Exception("Kafka error"))

    with pytest.raises(Exception, match="Kafka error"):
        await mock_producer.send_reservation(
            slot_id=sample_slot_id,
            user_id=sample_user_id,
            idempotency_key="test-key"
        )


@pytest.mark.asyncio
async def test_producer_send_dlq(mock_producer, sample_reservation_message):
    """Test sending message to DLQ"""
    mock_producer.producer.send = AsyncMock()

    await mock_producer.send_dlq(
        original_message=sample_reservation_message,
        error="Processing failed",
        retry_count=3
    )

    mock_producer.producer.send.assert_called_once()
    call_args = mock_producer.producer.send.call_args

    # Check DLQ message structure
    dlq_value = call_args.kwargs["value"]
    assert dlq_value["original_message"] == sample_reservation_message
    assert dlq_value["error"] == "Processing failed"
    assert dlq_value["retry_count"] == 3


@pytest.mark.asyncio
async def test_producer_health_check_healthy(mock_producer):
    """Test health check when producer is healthy"""
    mock_producer.producer._closed = False

    result = await mock_producer.health_check()

    assert result is True


@pytest.mark.asyncio
async def test_producer_health_check_unhealthy(mock_producer):
    """Test health check when producer is closed"""
    mock_producer.producer._closed = True

    result = await mock_producer.health_check()

    assert result is False


@pytest.mark.asyncio
async def test_producer_health_check_none():
    """Test health check when producer is None"""
    producer = ProducerService()
    producer.producer = None

    result = await producer.health_check()

    assert result is False
