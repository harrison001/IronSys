"""
Outbox Pattern Implementation
Ensures reliable event publishing with transactional guarantees
"""
import asyncio
import json
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime
from enum import Enum

from app.services.database import db
from app.services.producer import producer
from prometheus_client import Counter, Histogram

logger = logging.getLogger(__name__)

# Metrics
OUTBOX_EVENTS_CREATED = Counter(
    "ironsys_outbox_events_created_total",
    "Total outbox events created",
    ["event_type"],
)
OUTBOX_EVENTS_PUBLISHED = Counter(
    "ironsys_outbox_events_published_total",
    "Total outbox events published",
    ["event_type"],
)
OUTBOX_EVENTS_FAILED = Counter(
    "ironsys_outbox_events_failed_total",
    "Total outbox events failed to publish",
    ["event_type"],
)
OUTBOX_PUBLISHING_DURATION = Histogram(
    "ironsys_outbox_publishing_duration_seconds",
    "Outbox event publishing duration",
)


class EventType(str, Enum):
    """Event types"""
    RESERVATION_CREATED = "reservation.created"
    RESERVATION_CANCELLED = "reservation.cancelled"
    SLOT_UPDATED = "slot.updated"
    SLOT_CAPACITY_CHANGED = "slot.capacity.changed"


class OutboxService:
    """
    Outbox service for reliable event publishing

    Pattern:
    1. Write to database + outbox in same transaction
    2. Background worker polls outbox for unpublished events
    3. Publish events to Kafka
    4. Mark events as published

    Guarantees:
    - At-least-once delivery
    - Events are never lost (even if Kafka is down)
    - Events are published in order (per aggregate)
    """

    def __init__(self, poll_interval: int = 5, batch_size: int = 100):
        self.poll_interval = poll_interval
        self.batch_size = batch_size
        self.running = False
        self._task: Optional[asyncio.Task] = None

    async def create_event(
        self,
        event_type: EventType,
        aggregate_id: str,
        payload: Dict[str, Any],
        conn=None,
    ) -> int:
        """
        Create an outbox event (transactionally with business operation)

        Args:
            event_type: Type of event
            aggregate_id: ID of the aggregate (e.g., reservation_id, slot_id)
            payload: Event payload
            conn: Database connection (must be part of a transaction)

        Returns:
            Event ID
        """
        if conn is None:
            raise ValueError("Connection is required for transactional outbox")

        # Insert into event_log
        result = await conn.fetchrow(
            """
            INSERT INTO event_log (event_type, aggregate_id, payload, created_at, version)
            VALUES ($1, $2, $3, $4, 1)
            RETURNING id
            """,
            event_type.value,
            aggregate_id,
            json.dumps(payload),
            datetime.utcnow(),
        )

        event_id = result["id"]
        OUTBOX_EVENTS_CREATED.labels(event_type=event_type.value).inc()

        logger.debug(
            f"Outbox event created: id={event_id}, type={event_type}, aggregate={aggregate_id}"
        )

        return event_id

    async def get_unpublished_events(self, limit: int = 100) -> List[Dict[str, Any]]:
        """
        Get unpublished events from outbox

        Args:
            limit: Maximum number of events to fetch

        Returns:
            List of unpublished events
        """
        rows = await db.fetch(
            """
            SELECT id, event_type, aggregate_id, payload, created_at, version
            FROM event_log
            WHERE processed_at IS NULL
            ORDER BY created_at ASC, id ASC
            LIMIT $1
            FOR UPDATE SKIP LOCKED
            """,
            limit,
        )

        return [dict(row) for row in rows]

    async def publish_event(self, event: Dict[str, Any]) -> bool:
        """
        Publish a single event to Kafka

        Args:
            event: Event to publish

        Returns:
            True if published successfully
        """
        event_id = event["id"]
        event_type = event["event_type"]
        aggregate_id = event["aggregate_id"]
        payload = json.loads(event["payload"]) if isinstance(event["payload"], str) else event["payload"]

        try:
            # Determine Kafka topic based on event type
            if event_type.startswith("reservation"):
                topic = "reservations"
            elif event_type.startswith("slot"):
                topic = "slots"
            else:
                topic = "events"

            # Publish to Kafka using aggregate_id as partition key
            kafka_message = {
                "event_id": event_id,
                "event_type": event_type,
                "aggregate_id": aggregate_id,
                "payload": payload,
                "created_at": event["created_at"].isoformat() if isinstance(event["created_at"], datetime) else event["created_at"],
                "version": event["version"],
            }

            # Send with aggregate_id as key for ordering
            await producer.producer.send(
                topic=topic,
                value=kafka_message,
                key=f"aggregate:{aggregate_id}",
            )

            OUTBOX_EVENTS_PUBLISHED.labels(event_type=event_type).inc()

            logger.info(
                f"Outbox event published: id={event_id}, type={event_type}, topic={topic}"
            )

            return True

        except Exception as e:
            logger.error(
                f"Failed to publish outbox event {event_id}: {e}", exc_info=True
            )
            OUTBOX_EVENTS_FAILED.labels(event_type=event_type).inc()
            return False

    async def mark_as_published(self, event_id: int):
        """
        Mark event as published

        Args:
            event_id: ID of the event
        """
        await db.execute(
            """
            UPDATE event_log
            SET processed_at = $1
            WHERE id = $2
            """,
            datetime.utcnow(),
            event_id,
        )

    async def publish_batch(self, events: List[Dict[str, Any]]) -> int:
        """
        Publish a batch of events

        Args:
            events: List of events to publish

        Returns:
            Number of successfully published events
        """
        published_count = 0

        for event in events:
            with OUTBOX_PUBLISHING_DURATION.time():
                success = await self.publish_event(event)

                if success:
                    await self.mark_as_published(event["id"])
                    published_count += 1
                else:
                    # Log failure but continue with other events
                    logger.warning(
                        f"Skipping failed event {event['id']}, will retry later"
                    )

        return published_count

    async def process_outbox(self):
        """
        Process outbox events (background task)
        """
        logger.info("Outbox processor started")

        while self.running:
            try:
                # Fetch unpublished events
                events = await self.get_unpublished_events(limit=self.batch_size)

                if events:
                    logger.info(f"Processing {len(events)} outbox events")
                    published = await self.publish_batch(events)
                    logger.info(f"Published {published}/{len(events)} outbox events")
                else:
                    # No events, sleep
                    await asyncio.sleep(self.poll_interval)

            except Exception as e:
                logger.error(f"Outbox processor error: {e}", exc_info=True)
                await asyncio.sleep(self.poll_interval)

        logger.info("Outbox processor stopped")

    def start(self):
        """Start outbox processor"""
        if not self.running:
            self.running = True
            self._task = asyncio.create_task(self.process_outbox())
            logger.info("Outbox service started")

    async def stop(self):
        """Stop outbox processor"""
        if self.running:
            self.running = False
            if self._task:
                self._task.cancel()
                try:
                    await self._task
                except asyncio.CancelledError:
                    pass
            logger.info("Outbox service stopped")

    async def get_stats(self) -> Dict[str, Any]:
        """Get outbox statistics"""
        result = await db.fetchrow(
            """
            SELECT
                COUNT(*) FILTER (WHERE processed_at IS NULL) as pending,
                COUNT(*) FILTER (WHERE processed_at IS NOT NULL) as published,
                COUNT(*) as total,
                MIN(created_at) FILTER (WHERE processed_at IS NULL) as oldest_pending
            FROM event_log
            """
        )

        return {
            "pending": result["pending"],
            "published": result["published"],
            "total": result["total"],
            "oldest_pending": result["oldest_pending"].isoformat() if result["oldest_pending"] else None,
        }


# Global outbox service instance
outbox_service = OutboxService()
