"""
IronSys FastAPI Application
Four Pillars of Performance:
1. Parallel Reads (lock-free, cache-first)
2. Serialized Writes (single writer per partition)
3. Read/Write Separation (write path mutates truth; read path serves snapshots)
4. Asynchronous State (event-driven consistency, replayable)
"""
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Dict, Any
from uuid import UUID
import uuid

from fastapi import FastAPI, HTTPException, Header, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import (
    Counter,
    Histogram,
    Gauge,
    generate_latest,
    CONTENT_TYPE_LATEST,
)

from app.config.settings import settings
from app.models.schemas import (
    ReservationRequest,
    ReservationResponse,
    SlotResponse,
    HealthResponse,
    ErrorResponse,
)
from app.services.database import db
from app.services.cache import cache
from app.services.producer import producer

# Configure logging
logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Prometheus metrics
REQUESTS_TOTAL = Counter(
    "ironsys_requests_total",
    "Total requests",
    ["method", "endpoint", "status"],
)
REQUEST_DURATION = Histogram(
    "ironsys_request_duration_seconds",
    "Request duration",
    ["method", "endpoint"],
)
CACHE_HITS = Counter(
    "ironsys_cache_hits_total",
    "Cache hits",
    ["type"],  # fresh, stale, miss
)
RESERVATIONS_CREATED = Counter(
    "ironsys_reservations_created_total",
    "Reservations created",
)
KAFKA_MESSAGES_SENT = Counter(
    "ironsys_kafka_messages_sent_total",
    "Kafka messages sent",
    ["topic"],
)
ACTIVE_CONNECTIONS = Gauge(
    "ironsys_active_connections",
    "Active database connections",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events"""
    # Startup
    logger.info("Starting IronSys API...")
    await db.connect()
    await cache.connect()
    await producer.start()
    logger.info("IronSys API started successfully")

    yield

    # Shutdown
    logger.info("Shutting down IronSys API...")
    await producer.stop()
    await cache.disconnect()
    await db.disconnect()
    logger.info("IronSys API stopped")


app = FastAPI(
    title="IronSys API",
    description="High-performance reservation system - From Locks to Actors",
    version="1.0.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    """Middleware to track metrics"""
    with REQUEST_DURATION.labels(
        method=request.method,
        endpoint=request.url.path,
    ).time():
        response = await call_next(request)
        REQUESTS_TOTAL.labels(
            method=request.method,
            endpoint=request.url.path,
            status=response.status_code,
        ).inc()
        return response


@app.get("/health", response_model=HealthResponse)
async def health_check():
    """Health check endpoint"""
    services = {
        "database": "healthy" if await db.health_check() else "unhealthy",
        "cache": "healthy" if await cache.health_check() else "unhealthy",
        "producer": "healthy" if await producer.health_check() else "unhealthy",
    }

    status = "healthy" if all(s == "healthy" for s in services.values()) else "degraded"

    return HealthResponse(
        status=status,
        timestamp=datetime.utcnow(),
        services=services,
    )


@app.get("/metrics")
async def metrics():
    """Prometheus metrics endpoint"""
    return PlainTextResponse(
        generate_latest(),
        media_type=CONTENT_TYPE_LATEST,
    )


@app.post("/reserve", response_model=ReservationResponse, status_code=202)
async def reserve_slot(
    request: ReservationRequest,
    idempotency_key: str = Header(None, alias="Idempotency-Key"),
):
    """
    Reserve a slot (Write Path - Pillar 2 & 3)
    - Enqueues reservation command to Kafka
    - Returns 202 Accepted (async processing)
    - Uses slot_id as partition key for ordered processing
    """
    try:
        # Use header idempotency key or generate from request
        idem_key = idempotency_key or request.idempotency_key or f"{request.user_id}:{request.slot_id}"

        # Check if already processing (optional optimization)
        # In production, this would check a distributed lock or cache

        # Send to Kafka (async write path)
        kafka_result = await producer.send_reservation(
            slot_id=str(request.slot_id),
            user_id=str(request.user_id),
            idempotency_key=idem_key,
            metadata=request.metadata,
        )

        KAFKA_MESSAGES_SENT.labels(topic=settings.kafka_topic).inc()
        RESERVATIONS_CREATED.inc()

        logger.info(
            f"Reservation enqueued: slot={request.slot_id}, "
            f"user={request.user_id}, partition={kafka_result['partition']}"
        )

        # Return 202 Accepted - processing will happen async
        return ReservationResponse(
            id=uuid.uuid4(),  # Temporary ID, real ID assigned by worker
            slot_id=request.slot_id,
            user_id=request.user_id,
            status="pending",
            created_at=datetime.utcnow(),
            message="Reservation request accepted and queued for processing",
        )

    except Exception as e:
        logger.error(f"Reserve slot error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/slots/{slot_id}", response_model=SlotResponse)
async def get_slot(slot_id: UUID):
    """
    Get slot information (Read Path - Pillar 1 & 3)
    - Cache-first with SWR support
    - Lock-free parallel reads
    - Serves from snapshot (Redis cache)
    """
    cache_key = f"slot:{slot_id}"

    try:
        # Try cache with SWR (Stale-While-Revalidate)
        cached_data, is_stale = await cache.get_with_swr(cache_key)

        if cached_data:
            if is_stale:
                CACHE_HITS.labels(type="stale").inc()
                logger.debug(f"Cache SWR hit: {cache_key}")
            else:
                CACHE_HITS.labels(type="fresh").inc()
                logger.debug(f"Cache fresh hit: {cache_key}")

            return SlotResponse(
                **cached_data,
                from_cache=True,
                stale=is_stale,
            )

        # Cache miss - read from database
        CACHE_HITS.labels(type="miss").inc()
        logger.debug(f"Cache miss: {cache_key}")

        row = await db.fetchrow(
            """
            SELECT id, name, start_time, end_time, capacity,
                   reserved_count, created_at, updated_at
            FROM slots
            WHERE id = $1
            """,
            slot_id,
        )

        if not row:
            raise HTTPException(status_code=404, detail="Slot not found")

        # Build response
        slot_data = {
            "id": row["id"],
            "name": row["name"],
            "start_time": row["start_time"],
            "end_time": row["end_time"],
            "capacity": row["capacity"],
            "reserved_count": row["reserved_count"],
            "available": row["capacity"] - row["reserved_count"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

        # Update cache for future reads
        await cache.set(cache_key, slot_data, enable_swr=True)

        return SlotResponse(
            **slot_data,
            from_cache=False,
            stale=False,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Get slot error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/")
async def root():
    """Root endpoint"""
    return {
        "service": "IronSys API",
        "version": "1.0.0",
        "description": "From Locks to Actors - High-Performance Reservation System",
        "endpoints": {
            "health": "/health",
            "metrics": "/metrics",
            "reserve": "POST /reserve",
            "get_slot": "GET /slots/{slot_id}",
        },
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.api.main:app",
        host=settings.api_host,
        port=settings.api_port,
        workers=settings.api_workers,
        log_level=settings.log_level.lower(),
    )
