# IronSys Go Implementation

完整的 Go 实现，功能与 Python 版本完全对应。

## 项目结构

```
go/
├── cmd/
│   ├── api/
│   │   └── main.go              # API 服务入口
│   └── worker/
│       └── main.go              # Worker 服务入口
│
├── internal/
│   ├── api/
│   │   └── handlers.go          # HTTP 处理器
│   │
│   ├── config/
│   │   └── config.go            # 配置管理
│   │
│   ├── models/
│   │   └── models.go            # 数据模型
│   │
│   ├── service/
│   │   ├── database.go          # PostgreSQL 服务 (pgx)
│   │   ├── cache.go             # Redis 缓存服务 (含 SWR)
│   │   └── producer.go          # Kafka 生产者服务
│   │
│   └── worker/
│       └── consumer.go          # Kafka 消费者 Worker
│
├── Dockerfile.api               # API 容器镜像
├── Dockerfile.worker            # Worker 容器镜像
├── go.mod                       # Go 模块定义
└── go.sum                       # 依赖锁定
```

## 核心组件

### 1. 数据模型 (`internal/models/models.go`)
- `ReservationRequest` - 预订请求
- `ReservationResponse` - 预订响应
- `SlotResponse` - 时间槽信息
- `HealthResponse` - 健康检查响应
- `ReservationMessage` - Kafka 消息
- `DLQMessage` - 死信队列消息

### 2. 配置管理 (`internal/config/config.go`)
从环境变量加载配置：
- API 配置
- 数据库连接池
- Redis 缓存
- Kafka 设置
- Worker 配置
- 可观测性

### 3. 数据库服务 (`internal/service/database.go`)
基于 pgx/v5 的 PostgreSQL 服务：
- 连接池管理
- 事务支持
- 获取时间槽信息
- 创建预订（含幂等性检查）
- 健康检查

**核心方法：**
```go
func (s *DatabaseService) GetSlot(ctx context.Context, slotID uuid.UUID) (*models.Slot, error)
func (s *DatabaseService) CreateReservation(ctx context.Context, req *models.ReservationMessage) error
```

### 4. Redis 缓存服务 (`internal/service/cache.go`)
**Pillar 1: Parallel Reads** - 支持 Stale-While-Revalidate (SWR)

特性：
- 缓存优先读取
- SWR 支持（stale 数据降级）
- 自动序列化/反序列化
- 统计信息追踪

**核心方法：**
```go
func (s *CacheService) GetWithSWR(ctx context.Context, key string) (map[string]interface{}, bool, error)
func (s *CacheService) Set(ctx context.Context, key string, value interface{}, ttl int, enableSWR bool) error
func (s *CacheService) SetSlot(ctx context.Context, slot *models.Slot) error
```

### 5. Kafka 生产者服务 (`internal/service/producer.go`)
**Pillar 2: Serialized Writes** - 基于分区键的路由

特性：
- 同步生产者（等待所有副本确认）
- Hash 分区器（相同 slot_id 到相同分区）
- Snappy 压缩
- 重试机制
- DLQ 支持

**核心方法：**
```go
func (s *ProducerService) SendReservation(slotID, userID, idempotencyKey string, metadata map[string]interface{}) (map[string]interface{}, error)
func (s *ProducerService) SendDLQ(originalMessage models.ReservationMessage, errMsg string, retryCount int) error
```

### 6. API 处理器 (`internal/api/handlers.go`)
HTTP 路由处理器：

**端点：**
- `GET /` - 根路径
- `GET /health` - 健康检查
- `GET /metrics` - Prometheus 指标
- `POST /reserve` - 创建预订（写路径）
- `GET /slots/:id` - 获取时间槽（读路径）

**核心处理器：**
```go
func (h *Handler) ReserveSlot(c *gin.Context)   // 异步写入，返回 202 Accepted
func (h *Handler) GetSlot(c *gin.Context)       // 缓存优先读取，支持 SWR
func (h *Handler) HealthCheck(c *gin.Context)   // 检查所有服务状态
```

### 7. Kafka 消费者 Worker (`internal/worker/consumer.go`)
**Pillar 2 & 4: Actor-style + Async State**

特性：
- Consumer Group 支持
- 分区级并行处理
- 幂等性保证
- 重试机制（指数退避）
- DLQ 失败消息处理
- 缓存刷新
- 优雅关闭

**核心逻辑：**
```go
func (w *ReservationWorker) processMessage(ctx context.Context, message *sarama.ConsumerMessage) error
func (w *ReservationWorker) refreshSlotCache(ctx context.Context, slotID string) error
```

## 四大性能支柱实现

### 1. ✅ Parallel Reads（并行读取）
**实现：** `service/cache.go`
- Redis 缓存优先
- `GetWithSWR()` 支持 stale 数据降级
- 无锁并发访问
- 目标：≥50,000 RPS

### 2. ✅ Serialized Writes（序列化写入）
**实现：** `service/producer.go` + `worker/consumer.go`
- Kafka 分区键路由：`slot:${slotID}`
- Hash 分区器确保相同槽到相同分区
- Consumer Group 每分区单一消费者
- Actor 模式：每个槽单一写入者
- 目标：≥5,000 RPS

### 3. ✅ Read/Write Separation（读写分离）
**实现：** `api/handlers.go`
- **写路径：** API → Kafka → Worker → DB → Cache
  - `POST /reserve` 立即返回 202
  - 异步处理，背压由 Kafka 处理
- **读路径：** API → Cache (→ DB on miss)
  - `GET /slots/:id` 缓存优先
  - 完全隔离，零竞争

### 4. ✅ Asynchronous State（异步状态）
**实现：** `worker/consumer.go`
- 事件驱动架构（Kafka）
- 幂等性处理（数据库唯一约束）
- 可重放消息
- DLQ 支持失败消息
- 自动缓存刷新

## 依赖管理

### 核心依赖
```go
github.com/Shopify/sarama v1.38.1           // Kafka 客户端
github.com/gin-gonic/gin v1.9.1             // Web 框架
github.com/go-redis/redis/v8 v8.11.5        // Redis 客户端
github.com/google/uuid v1.5.0               // UUID 支持
github.com/jackc/pgx/v5 v5.5.1              // PostgreSQL 驱动
github.com/prometheus/client_golang v1.18.0 // Prometheus 指标
```

## 构建和运行

### 本地开发

```bash
# 安装依赖
cd go
go mod download

# 运行 API 服务
go run cmd/api/main.go

# 运行 Worker 服务
go run cmd/worker/main.go
```

### Docker 构建

```bash
# 构建 API 镜像
docker build -t ironsys-go-api:latest -f Dockerfile.api .

# 构建 Worker 镜像
docker build -t ironsys-go-worker:latest -f Dockerfile.worker .
```

### 使用 Docker Compose

```bash
# 从项目根目录
make up

# 只启动 Go 服务
docker-compose up -d go-api go-worker
```

## 配置

环境变量配置（参考 `.env.example`）：

```bash
# Kafka
KAFKA_BROKERS=localhost:9092
KAFKA_TOPIC=reservations
KAFKA_DLQ_TOPIC=reservations-dlq
KAFKA_GROUP_ID=iron-worker-go

# Redis
REDIS_URL=redis://localhost:6379/0
REDIS_CACHE_TTL=300
REDIS_SWR_TTL=60

# PostgreSQL
DATABASE_URL=postgresql://dev:dev@localhost:5432/ironsys

# API
API_HOST=0.0.0.0
API_PORT=8000

# Worker
WORKER_BATCH_SIZE=100
WORKER_MAX_RETRIES=3
WORKER_RETRY_BACKOFF_MS=1000
```

## API 示例

### 健康检查
```bash
curl http://localhost:8002/health
```

### 获取时间槽
```bash
curl http://localhost:8002/slots/11111111-1111-1111-1111-111111111111
```

### 创建预订
```bash
curl -X POST http://localhost:8002/reserve \
  -H "Content-Type: application/json" \
  -d '{
    "slot_id": "11111111-1111-1111-1111-111111111111",
    "user_id": "22222222-2222-2222-2222-222222222222"
  }'
```

## 性能优化

### 数据库
- 连接池配置：`DB_POOL_MIN_SIZE=10`, `DB_POOL_MAX_SIZE=50`
- 使用 pgx/v5（高性能驱动）
- 事务批量处理

### Redis
- 连接池：`REDIS_POOL_MAX_CONNECTIONS=50`
- SWR 支持降低延迟抖动
- 自动过期策略

### Kafka
- 同步生产者（确保可靠性）
- Snappy 压缩
- Hash 分区（负载均衡）
- Consumer Group（水平扩展）

### Worker
- 批量处理消息
- 指数退避重试
- 优雅关闭（排空消息）

## 监控

### Prometheus 指标
通过 `/metrics` 端点暴露：
- HTTP 请求指标
- Kafka 生产/消费指标
- 缓存命中率
- 数据库连接池状态

### 日志
结构化日志输出：
- 服务启动/关闭
- 消息处理
- 错误和重试
- 缓存命中/未命中

## 测试

```bash
# 运行所有测试
go test -v -race -cover ./...

# 运行特定包测试
go test -v ./internal/service
go test -v ./internal/api

# 生成覆盖率报告
go test -coverprofile=coverage.out ./...
go tool cover -html=coverage.out
```

## 故障排除

### 常见问题

**1. Kafka 连接失败**
```
Error: failed to create Kafka producer: dial tcp: connection refused
```
解决：确保 Kafka 已启动，检查 `KAFKA_BROKERS` 配置。

**2. 数据库连接失败**
```
Error: failed to connect to database: connection refused
```
解决：检查 `DATABASE_URL` 配置，确保 PostgreSQL 已启动。

**3. Redis 连接失败**
```
Error: failed to ping Redis: connection refused
```
解决：检查 `REDIS_URL` 配置，确保 Redis 已启动。

### 调试模式

```bash
# 设置日志级别为 DEBUG
export LOG_LEVEL=DEBUG
go run cmd/api/main.go
```

## 对比 Python 实现

| 特性 | Python (FastAPI) | Go (Gin) |
|------|------------------|----------|
| Web 框架 | FastAPI (异步) | Gin (高性能) |
| 数据库驱动 | asyncpg | pgx/v5 |
| Redis 客户端 | redis-py | go-redis |
| Kafka 客户端 | aiokafka | Sarama |
| 并发模型 | asyncio | goroutines |
| 类型系统 | Pydantic | struct tags |
| 性能 | 高 | 更高 |
| 内存占用 | 较高 | 较低 |

两者功能完全一致，可根据团队技术栈选择。

## 贡献

欢迎贡献！请保持与 Python 实现的功能对等。

## 许可证

MIT License
