"""
Pydantic schemas for API requests/responses
"""
from datetime import datetime
from typing import Optional, Dict, Any
from uuid import UUID
from pydantic import BaseModel, Field


class ReservationRequest(BaseModel):
    """Request to reserve a slot"""

    slot_id: UUID = Field(..., description="ID of the slot to reserve")
    user_id: UUID = Field(..., description="ID of the user making the reservation")
    idempotency_key: Optional[str] = Field(
        None, description="Optional idempotency key for deduplication"
    )
    metadata: Optional[Dict[str, Any]] = Field(
        None, description="Additional metadata"
    )


class ReservationResponse(BaseModel):
    """Response after reservation request"""

    id: UUID = Field(..., description="Reservation ID")
    slot_id: UUID
    user_id: UUID
    status: str = Field(default="pending", description="Reservation status")
    created_at: datetime
    message: str = Field(
        default="Reservation request accepted", description="Status message"
    )


class SlotResponse(BaseModel):
    """Slot information response"""

    id: UUID
    name: str
    start_time: datetime
    end_time: datetime
    capacity: int = Field(..., description="Total capacity")
    reserved_count: int = Field(..., description="Number of reservations")
    available: int = Field(..., description="Available spots")
    created_at: datetime
    updated_at: datetime
    from_cache: bool = Field(
        default=False, description="Whether data came from cache"
    )
    stale: bool = Field(
        default=False, description="Whether data is stale (SWR mode)"
    )


class HealthResponse(BaseModel):
    """Health check response"""

    status: str = Field(default="healthy")
    timestamp: datetime
    services: Dict[str, str] = Field(
        default_factory=dict, description="Status of dependent services"
    )


class ErrorResponse(BaseModel):
    """Error response"""

    error: str
    detail: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class MetricsSnapshot(BaseModel):
    """Snapshot of current metrics"""

    requests_total: int
    requests_per_second: float
    avg_latency_ms: float
    p95_latency_ms: float
    p99_latency_ms: float
    cache_hit_rate: float
    kafka_lag: int
