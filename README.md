# IronSys - From Locks to Actors

> *"We don't fight locks — we redesign contention."*
> *"Locks are a human reflex to inconsistency; asynchrony is computation's natural posture."* — **Harrison**

A **production-flavored blueprint** for high-concurrency distributed systems that demonstrates the **Four Pillars of Performance**.

---

## Four Pillars of Performance

### 1. Parallel Reads (lock-free, cache-first)
- Redis cache with Stale-While-Revalidate (SWR) support
- Lock-free reads from snapshots
- ≥50,000 RPS cache-hit performance

### 2. Serialized Writes (single writer per partition)
- Actor-style processing: one writer per slot via Kafka partitioning
- Eliminates write contention at the data structure level
- ≥5,000 RPS sustained write throughput

### 3. Read/Write Separation
- Write path: enqueue → process → persist → cache refresh
- Read path: serve from cache snapshot
- Complete isolation prevents read contention

### 4. Asynchronous State (event-driven consistency)
- Event-sourced design with Kafka
- Replayable message processing
- Idempotent handlers with bounded lag recovery

---

## Architecture

```
┌─────────────────┐         ┌─────────────────┐
│   Client        │────────▶│   API Server    │
│   (Load Test)   │◀────────│  (FastAPI/Gin)  │
└─────────────────┘         └────────┬────────┘
                                     │
                    ┌────────────────┼────────────────┐
                    │                │                │
                    ▼                ▼                ▼
            ┌───────────┐    ┌───────────┐   ┌──────────┐
            │   Redis   │    │   Kafka   │   │ Postgres │
            │  (Cache)  │    │  (Queue)  │   │   (DB)   │
            └───────────┘    └─────┬─────┘   └──────────┘
                                   │
                                   ▼
                          ┌────────────────┐
                          │  Worker Pool   │
                          │  (Consumers)   │
                          └────────────────┘
                                   │
                    ┌──────────────┼──────────────┐
                    │              │              │
                    ▼              ▼              ▼
            [Partition 0]  [Partition 1]  [Partition N]
            Actor-style    Actor-style    Actor-style
            Single Writer  Single Writer  Single Writer
```

---

## Technology Stack

### Python Implementation
- **FastAPI** - Modern async web framework
- **aiokafka** - Async Kafka client
- **redis** - Async Redis client with SWR
- **asyncpg** - High-performance PostgreSQL driver

### Go Implementation
- **Gin/Fiber** - Fast HTTP framework
- **Sarama** - Kafka client
- **go-redis** - Redis client
- **pgx** - PostgreSQL driver

### Infrastructure
- **Kafka** - Event streaming platform
- **Redis** - Cache layer
- **PostgreSQL** - Persistent storage
- **Prometheus** - Metrics collection
- **Grafana** - Monitoring dashboards

---

## Quick Start

### Prerequisites
- Docker & Docker Compose
- Make (optional but recommended)

### One-Command Startup

```bash
# Clone the repository
git clone <repository-url>
cd IronSys

# Copy environment file
cp .env.example .env

# Start all services
make up
```

That's it! The system will:
1. Start PostgreSQL, Redis, Kafka, Zookeeper
2. Run database migrations
3. Start Python & Go API servers
4. Start Python & Go workers
5. Launch Prometheus & Grafana

### Access Points

| Service | URL | Credentials |
|---------|-----|-------------|
| Python API | http://localhost:8001 | - |
| Go API | http://localhost:8002 | - |
| Kafka UI | http://localhost:8080 | - |
| Grafana | http://localhost:3000 | admin/admin |
| Prometheus | http://localhost:9090 | - |

---

## API Endpoints

### POST /reserve
Reserve a slot (write path - async processing)

**Request:**
```json
{
  "slot_id": "11111111-1111-1111-1111-111111111111",
  "user_id": "22222222-2222-2222-2222-222222222222",
  "metadata": {}
}
```

**Response (202 Accepted):**
```json
{
  "id": "reservation-uuid",
  "slot_id": "slot-uuid",
  "user_id": "user-uuid",
  "status": "pending",
  "created_at": "2025-01-01T00:00:00Z",
  "message": "Reservation request accepted and queued for processing"
}
```

### GET /slots/{id}
Get slot information (read path - cache-first with SWR)

**Response:**
```json
{
  "id": "11111111-1111-1111-1111-111111111111",
  "name": "Morning Slot",
  "start_time": "2025-01-02T08:00:00Z",
  "end_time": "2025-01-02T10:00:00Z",
  "capacity": 100,
  "reserved_count": 45,
  "available": 55,
  "from_cache": true,
  "stale": false
}
```

---

## Running Load Tests

### Using Locust

```bash
# Install Locust
pip install locust

# Run load test
cd load-tests
locust -f locustfile.py --headless -u 1000 -r 100 -t 60s --host=http://localhost:8001

# Or with UI
locust -f locustfile.py --host=http://localhost:8001
# Then visit http://localhost:8089
```

### Using k6

```bash
# Install k6
# macOS: brew install k6
# Linux: See https://k6.io/docs/getting-started/installation/

# Run load test
cd load-tests
k6 run k6-test.js
```

---

## Performance Targets

All metrics measured on local dev box with Docker Compose.

| Metric | Target | Pillar |
|--------|--------|--------|
| Write throughput | ≥5,000 RPS | 2, 4 |
| Write P99 latency | <250ms | 2, 4 |
| Read throughput (cache hit) | ≥50,000 RPS | 1, 3 |
| Read P95 latency (cache hit) | <20ms | 1, 3 |
| Read throughput (cache miss) | ≥10,000 RPS | 3 |
| Read P95 latency (cache miss) | <60ms | 3 |
| Kafka lag recovery | Bounded, recovers after spikes | 4 |
| Uptime (60min run) | No message loss | All |

---

## Development

### Project Structure

```
IronSys/
├── python/                  # Python implementation
│   ├── app/
│   │   ├── api/            # FastAPI application
│   │   ├── worker/         # Kafka consumer
│   │   ├── models/         # Data models
│   │   ├── services/       # Business logic
│   │   └── config/         # Configuration
│   ├── tests/              # Unit tests
│   ├── Dockerfile.api      # API container
│   └── Dockerfile.worker   # Worker container
│
├── go/                      # Go implementation
│   ├── cmd/                # Entry points
│   ├── internal/           # Internal packages
│   ├── pkg/                # Public packages
│   └── Dockerfile.*        # Container images
│
├── infra/                   # Infrastructure
│   ├── docker/             # Docker configs
│   ├── prometheus/         # Prometheus config
│   └── grafana/            # Grafana dashboards
│
├── load-tests/             # Load testing
│   ├── locustfile.py       # Locust scenarios
│   └── k6-test.js          # k6 scenarios
│
├── db/                      # Database
│   └── migrations/         # SQL migrations
│
├── docs/                    # Documentation
├── docker-compose.yml      # Service orchestration
├── Makefile               # Development commands
└── README.md              # This file
```

### Running Tests

```bash
# Python tests
make test-python

# Go tests
make test-go

# Linting
make lint-python
make lint-go
```

### Useful Commands

```bash
# View logs
make logs

# Stop services
make down

# Clean everything
make clean

# Rebuild and restart
make rebuild

# Access database
make psql

# Access Redis
make redis-cli

# Monitor Kafka lag
make monitor-lag

# Create Kafka topics manually
make create-topics
```

---

## Design Decisions & Tradeoffs

### Why Actor-Style Processing?

Traditional lock-based approaches create contention:
- Multiple threads competing for the same lock
- Context switches and cache invalidation
- Unpredictable latency spikes

Actor-style processing (via Kafka partitioning):
- One writer per slot (deterministic routing)
- No lock contention
- Predictable, bounded latency

**Tradeoff:** Slightly higher complexity in partition management.

### Why Cache-First Reads?

Direct database reads under high load:
- Connection pool exhaustion
- Lock contention on hot rows
- Unpredictable query performance

Cache-first with SWR:
- Massive read scalability (50,000+ RPS)
- Predictable sub-20ms latency
- Graceful degradation with stale data

**Tradeoff:** Eventual consistency (acceptable for slot availability display).

### Why Async Write Path?

Synchronous writes:
- Client waits for entire processing chain
- Timeouts under load
- Poor user experience

Async writes (202 Accepted):
- Immediate client response
- Kafka handles backpressure
- Workers process at sustainable rate

**Tradeoff:** Need to handle eventual processing status updates.

---

## Observability

### Prometheus Metrics

**API Metrics:**
- `ironsys_requests_total` - Total requests by endpoint/status
- `ironsys_request_duration_seconds` - Request latency histogram
- `ironsys_cache_hits_total` - Cache hits by type (fresh/stale/miss)
- `ironsys_reservations_created_total` - Reservations enqueued
- `ironsys_kafka_messages_sent_total` - Kafka messages sent

**Worker Metrics:**
- `ironsys_worker_messages_consumed_total` - Messages consumed by partition
- `ironsys_worker_messages_processed_total` - Successfully processed messages
- `ironsys_worker_messages_failed_total` - Failed messages
- `ironsys_worker_processing_duration_seconds` - Processing time
- `ironsys_worker_batch_size` - Batch size distribution
- `ironsys_worker_kafka_lag` - Consumer lag by partition

### Grafana Dashboards

Access Grafana at http://localhost:3000 (admin/admin)

Pre-configured dashboards show:
- Request rates and latencies
- Cache hit rates
- Kafka throughput and lag
- Database connection pools
- Error rates

---

## Contributing

This is a blueprint/reference implementation. Feel free to:
- Adapt patterns to your use case
- Swap technologies (e.g., NATS for Kafka)
- Add features (WebSocket notifications, sharding, etc.)

---

## License

MIT License - See LICENSE file

---

## Credits

Inspired by the philosophy: *"Locks are a human reflex to inconsistency; asynchrony is computation's natural posture."*

Built with modern distributed systems best practices.

---

## ⭐ v1.1.0 Updates (2025-10-18)

### ✅ Production-Ready Enhancements

We've significantly improved the production readiness of IronSys with the following additions:

#### 🧪 **Unit Tests** (28+ test cases)
- Comprehensive test coverage for cache, producer, and API services
- Located in `python/tests/`
- Run with: `pytest tests/ -v --cov=app`

#### 🔌 **Circuit Breakers**
- Protects against cascading failures
- Three-state model: CLOSED → OPEN → HALF_OPEN
- Automatic recovery attempts
- Prometheus metrics for all services (database, cache, Kafka)

#### 🚦 **Rate Limiting**
- Token bucket algorithm
- Multi-dimensional: IP, user, endpoint
- Configurable rates and burst capacity
- HTTP 429 responses with retry-after hints

#### 🛡️ **Improved Reliability**
- Fixed database connection leak in worker
- Optimized SWR cache with Redis Pipeline (50% fewer RTTs)
- Timeout protection on all external calls
- Better error handling and logging

#### 📊 **Enhanced Monitoring**
- New Grafana dashboard: "IronSys - System Overview"
- Circuit breaker state visualization
- Rate limiter metrics
- Performance panels for all endpoints
- Access at: http://localhost:3000

**See [IMPROVEMENTS.md](./IMPROVEMENTS.md) for detailed documentation.**

---

## Next Steps (Optional Enhancements)

1. **Add Outbox Pattern** - Reliable event publishing
2. **Add WebSocket Push** - Real-time reservation updates
3. **Add Horizontal Sharding** - Scale beyond single Kafka cluster
4. **Add DLQ Replay** - Automated retry of failed messages
5. **Add OpenTelemetry** - Distributed tracing
6. ~~**Add Unit Tests**~~ ✅ **COMPLETED** - Comprehensive test coverage

---

For questions, issues, or contributions, please open an issue on GitHub.
