"""
IronSys Kafka Consumer Worker
Pillar 2 & 4: Actor-style single writer per partition + Async state management
"""
import asyncio
import json
import logging
from typing import Dict, Any, List
from datetime import datetime
import signal

from aiokafka import AIOKafkaConsumer, TopicPartition
from aiokafka.errors import KafkaError
from prometheus_client import Counter, Histogram, Gauge, start_http_server

from app.config.settings import settings
from app.services.database import db
from app.services.cache import cache
from app.services.producer import producer

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Prometheus metrics
MESSAGES_CONSUMED = Counter(
    "ironsys_worker_messages_consumed_total",
    "Total messages consumed",
    ["partition"],
)
MESSAGES_PROCESSED = Counter(
    "ironsys_worker_messages_processed_total",
    "Successfully processed messages",
)
MESSAGES_FAILED = Counter(
    "ironsys_worker_messages_failed_total",
    "Failed messages",
)
PROCESSING_DURATION = Histogram(
    "ironsys_worker_processing_duration_seconds",
    "Message processing duration",
)
BATCH_SIZE = Histogram(
    "ironsys_worker_batch_size",
    "Batch size",
)
KAFKA_LAG = Gauge(
    "ironsys_worker_kafka_lag",
    "Kafka consumer lag",
    ["partition"],
)
DB_OPERATIONS = Counter(
    "ironsys_worker_db_operations_total",
    "Database operations",
    ["operation", "status"],
)


class ReservationWorker:
    """
    Actor-style worker for processing reservations
    Each partition is processed by a single worker (single writer semantics)
    """

    def __init__(self):
        self.consumer: AIOKafkaConsumer = None
        self.running = False
        self.partition_processors: Dict[int, asyncio.Task] = {}

    async def start(self):
        """Initialize services and start consuming"""
        logger.info("Starting Reservation Worker...")

        # Connect to services
        await db.connect()
        await cache.connect()
        await producer.start()

        # Create Kafka consumer
        self.consumer = AIOKafkaConsumer(
            settings.kafka_topic,
            bootstrap_servers=settings.kafka_bootstrap_servers,
            group_id=settings.kafka_group_id,
            auto_offset_reset="earliest",
            enable_auto_commit=False,  # Manual commit after processing
            value_deserializer=lambda m: json.loads(m.decode("utf-8")),
            max_poll_records=settings.worker_batch_size,
            max_poll_interval_ms=30000,
        )

        await self.consumer.start()
        logger.info(f"Consumer started: group={settings.kafka_group_id}")

        # Start metrics server
        start_http_server(settings.metrics_port)
        logger.info(f"Metrics server started on port {settings.metrics_port}")

        self.running = True

        # Setup graceful shutdown
        loop = asyncio.get_event_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, lambda: asyncio.create_task(self.stop()))

        # Start consuming
        await self.consume()

    async def stop(self):
        """Graceful shutdown"""
        logger.info("Stopping worker...")
        self.running = False

        # Wait for partition processors to finish
        if self.partition_processors:
            await asyncio.gather(*self.partition_processors.values(), return_exceptions=True)

        # Stop services
        if self.consumer:
            await self.consumer.stop()

        await producer.stop()
        await cache.disconnect()
        await db.disconnect()

        logger.info("Worker stopped")

    async def consume(self):
        """Main consumption loop"""
        try:
            while self.running:
                # Fetch batch of messages
                data = await self.consumer.getmany(
                    timeout_ms=settings.worker_batch_timeout_ms,
                    max_records=settings.worker_batch_size,
                )

                if not data:
                    await asyncio.sleep(0.1)
                    continue

                # Process messages by partition (actor-style)
                for tp, messages in data.items():
                    MESSAGES_CONSUMED.labels(partition=tp.partition).inc(len(messages))
                    BATCH_SIZE.observe(len(messages))

                    logger.info(
                        f"Processing batch: partition={tp.partition}, "
                        f"count={len(messages)}, "
                        f"offsets={messages[0].offset}-{messages[-1].offset}"
                    )

                    # Process partition batch
                    await self.process_partition_batch(tp, messages)

                    # Commit offsets after successful processing
                    await self.consumer.commit({tp: messages[-1].offset + 1})

        except Exception as e:
            logger.error(f"Consumption error: {e}", exc_info=True)
            raise

    async def process_partition_batch(self, tp: TopicPartition, messages: List):
        """
        Process a batch of messages from a single partition
        Actor-style: serialized writes per partition
        """
        for message in messages:
            retry_count = 0
            max_retries = settings.worker_max_retries

            while retry_count <= max_retries:
                try:
                    with PROCESSING_DURATION.time():
                        await self.process_message(message.value)

                    MESSAGES_PROCESSED.inc()
                    break  # Success

                except Exception as e:
                    retry_count += 1
                    MESSAGES_FAILED.inc()

                    logger.error(
                        f"Processing failed (attempt {retry_count}/{max_retries}): {e}",
                        exc_info=True,
                    )

                    if retry_count > max_retries:
                        # Send to DLQ
                        await producer.send_dlq(
                            original_message=message.value,
                            error=str(e),
                            retry_count=retry_count,
                        )
                        logger.warning(f"Message sent to DLQ: {message.value}")
                    else:
                        # Backoff before retry
                        await asyncio.sleep(
                            settings.worker_retry_backoff_ms / 1000 * retry_count
                        )

    async def process_message(self, message: Dict[str, Any]):
        """
        Process a single reservation message
        Implements idempotency and cache refresh
        With improved error handling and connection management
        """
        slot_id = message["slot_id"]
        user_id = message["user_id"]
        idempotency_key = message["idempotency_key"]
        metadata = message.get("metadata", {})

        logger.debug(f"Processing reservation: slot={slot_id}, user={user_id}")

        conn = None
        try:
            # Use database transaction for atomicity with timeout
            conn = await asyncio.wait_for(db.acquire(), timeout=5.0)

            async with conn.transaction():
                # Check idempotency - has this been processed already?
                existing = await conn.fetchrow(
                    "SELECT id FROM reservations WHERE idempotency_key = $1",
                    idempotency_key,
                )

                if existing:
                    logger.info(f"Duplicate message (idempotent): {idempotency_key}")
                    DB_OPERATIONS.labels(operation="insert", status="duplicate").inc()
                    return  # Already processed

                # Check slot capacity
                slot = await conn.fetchrow(
                    """
                    SELECT id, capacity, reserved_count
                    FROM slots
                    WHERE id = $1
                    FOR UPDATE  -- Lock row for update
                    """,
                    slot_id,
                )

                if not slot:
                    DB_OPERATIONS.labels(operation="select", status="not_found").inc()
                    raise ValueError(f"Slot not found: {slot_id}")

                if slot["reserved_count"] >= slot["capacity"]:
                    DB_OPERATIONS.labels(operation="insert", status="capacity_full").inc()
                    raise ValueError(f"Slot is full: {slot_id}")

                # Insert reservation
                await conn.execute(
                    """
                    INSERT INTO reservations (slot_id, user_id, idempotency_key, status, metadata)
                    VALUES ($1, $2, $3, $4, $5)
                    """,
                    slot_id,
                    user_id,
                    idempotency_key,
                    "confirmed",
                    json.dumps(metadata),
                )

                # Update slot reserved count
                await conn.execute(
                    """
                    UPDATE slots
                    SET reserved_count = reserved_count + 1
                    WHERE id = $1
                    """,
                    slot_id,
                )

                DB_OPERATIONS.labels(operation="insert", status="success").inc()

                logger.info(
                    f"Reservation created: slot={slot_id}, user={user_id}, "
                    f"capacity={slot['reserved_count'] + 1}/{slot['capacity']}"
                )

        except asyncio.TimeoutError:
            logger.error(f"Database connection timeout for reservation: {idempotency_key}")
            raise
        finally:
            # Ensure connection is always released
            if conn is not None:
                await db.release(conn)

        # Refresh cache (Pillar 3: Read/Write Separation)
        # Use try-catch to prevent cache errors from failing the message
        try:
            await self.refresh_slot_cache(slot_id)
        except Exception as e:
            logger.error(f"Cache refresh failed (non-fatal): {e}")

    async def refresh_slot_cache(self, slot_id: str):
        """
        Refresh slot data in cache after write
        Ensures read path sees updated data
        """
        try:
            row = await db.fetchrow(
                """
                SELECT id, name, start_time, end_time, capacity,
                       reserved_count, created_at, updated_at
                FROM slots
                WHERE id = $1
                """,
                slot_id,
            )

            if row:
                slot_data = {
                    "id": str(row["id"]),
                    "name": row["name"],
                    "start_time": row["start_time"].isoformat(),
                    "end_time": row["end_time"].isoformat(),
                    "capacity": row["capacity"],
                    "reserved_count": row["reserved_count"],
                    "available": row["capacity"] - row["reserved_count"],
                    "created_at": row["created_at"].isoformat(),
                    "updated_at": row["updated_at"].isoformat(),
                }

                cache_key = f"slot:{slot_id}"
                await cache.set(cache_key, slot_data, enable_swr=True)

                logger.debug(f"Cache refreshed: {cache_key}")

        except Exception as e:
            logger.error(f"Cache refresh error: {e}")


async def main():
    """Main entry point"""
    worker = ReservationWorker()
    try:
        await worker.start()
    except KeyboardInterrupt:
        logger.info("Received interrupt signal")
    finally:
        await worker.stop()


if __name__ == "__main__":
    asyncio.run(main())
