"""
Kafka Producer Service
Pillar 2: Serialized Writes (single writer per partition via key-based routing)
"""
import json
import logging
import hashlib
from typing import Dict, Any, Optional
from aiokafka import AIOKafkaProducer
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config.settings import settings

logger = logging.getLogger(__name__)


class ProducerService:
    """Async Kafka producer with partitioning and retry logic"""

    def __init__(self):
        self.producer: Optional[AIOKafkaProducer] = None

    async def start(self):
        """Initialize and start Kafka producer"""
        try:
            self.producer = AIOKafkaProducer(
                bootstrap_servers=settings.kafka_bootstrap_servers,
                value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
                key_serializer=lambda k: k.encode("utf-8") if k else None,
                acks="all",  # Wait for all replicas
                compression_type="snappy",
                max_batch_size=16384,
                linger_ms=10,  # Small delay to batch messages
                retry_backoff_ms=100,
            )
            await self.producer.start()
            logger.info(
                f"Kafka producer started: {settings.kafka_bootstrap_servers}"
            )
        except Exception as e:
            logger.error(f"Failed to start Kafka producer: {e}")
            raise

    async def stop(self):
        """Stop Kafka producer"""
        if self.producer:
            await self.producer.stop()
            logger.info("Kafka producer stopped")

    def _get_partition_key(self, slot_id: str) -> str:
        """
        Generate partition key from slot_id
        Ensures all messages for the same slot go to the same partition
        This enables actor-style single-writer semantics per slot
        """
        return f"slot:{slot_id}"

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        reraise=True,
    )
    async def send_reservation(
        self, slot_id: str, user_id: str, idempotency_key: str, metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Send reservation message to Kafka
        Uses slot_id as partition key for ordered processing
        """
        if not self.producer:
            raise RuntimeError("Producer not started")

        message = {
            "slot_id": slot_id,
            "user_id": user_id,
            "idempotency_key": idempotency_key,
            "metadata": metadata or {},
            "timestamp": None,  # Will be set by serializer
        }

        partition_key = self._get_partition_key(slot_id)

        try:
            # Send to Kafka with partition key
            record_metadata = await self.producer.send(
                topic=settings.kafka_topic,
                value=message,
                key=partition_key,
            )

            logger.info(
                f"Message sent: topic={record_metadata.topic}, "
                f"partition={record_metadata.partition}, "
                f"offset={record_metadata.offset}, "
                f"key={partition_key}"
            )

            return {
                "topic": record_metadata.topic,
                "partition": record_metadata.partition,
                "offset": record_metadata.offset,
                "timestamp": record_metadata.timestamp,
            }

        except Exception as e:
            logger.error(f"Failed to send message: {e}")
            raise

    async def send_dlq(
        self,
        original_message: Dict[str, Any],
        error: str,
        retry_count: int,
    ):
        """Send failed message to Dead Letter Queue"""
        if not self.producer:
            raise RuntimeError("Producer not started")

        dlq_message = {
            "original_message": original_message,
            "error": error,
            "retry_count": retry_count,
            "timestamp": None,
        }

        try:
            await self.producer.send(
                topic=settings.kafka_dlq_topic,
                value=dlq_message,
            )
            logger.warning(
                f"Message sent to DLQ: {original_message.get('idempotency_key')}"
            )
        except Exception as e:
            logger.error(f"Failed to send message to DLQ: {e}")

    async def health_check(self) -> bool:
        """Check producer health"""
        try:
            return self.producer is not None and not self.producer._closed
        except Exception as e:
            logger.error(f"Producer health check failed: {e}")
            return False


# Global producer instance
producer = ProducerService()
