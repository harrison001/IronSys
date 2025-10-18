# IronSys Quick Start Guide

## 前置要求

- Docker 20.10+
- Docker Compose 2.0+
- Make (可选，但推荐)
- 8GB+ 可用内存

## 快速启动（5分钟）

### 1. 环境准备

```bash
# 复制环境配置文件
cp .env.example .env

# （可选）根据需要编辑 .env 文件
# vim .env
```

### 2. 启动基础设施

```bash
# 方式1: 使用 Makefile（推荐）
make up

# 方式2: 直接使用 Docker Compose
docker-compose up -d
```

等待 10-15 秒让所有服务健康启动。

### 3. 验证服务状态

```bash
# 查看服务状态
make ps

# 或
docker-compose ps

# 所有服务应显示为 "healthy" 或 "running"
```

### 4. 测试 API

#### 测试健康检查

```bash
# Python API
curl http://localhost:8001/health

# Go API
curl http://localhost:8002/health
```

#### 获取时间槽信息

```bash
# 使用预置的测试数据
curl http://localhost:8001/slots/11111111-1111-1111-1111-111111111111
```

预期响应：
```json
{
  "id": "11111111-1111-1111-1111-111111111111",
  "name": "Morning Slot",
  "capacity": 100,
  "reserved_count": 0,
  "available": 100,
  "from_cache": false,
  "stale": false
}
```

#### 创建预订

```bash
curl -X POST http://localhost:8001/reserve \
  -H "Content-Type: application/json" \
  -d '{
    "slot_id": "11111111-1111-1111-1111-111111111111",
    "user_id": "12345678-1234-1234-1234-123456789012"
  }'
```

预期响应（202 Accepted）：
```json
{
  "id": "...",
  "slot_id": "11111111-1111-1111-1111-111111111111",
  "user_id": "12345678-1234-1234-1234-123456789012",
  "status": "pending",
  "message": "Reservation request accepted and queued for processing"
}
```

### 5. 查看日志

```bash
# 查看所有服务日志
make logs

# 只查看特定服务
docker-compose logs -f python-api
docker-compose logs -f python-worker
```

## 访问监控界面

| 服务 | URL | 用户名/密码 |
|------|-----|-------------|
| Python API | http://localhost:8001 | - |
| Go API | http://localhost:8002 | - |
| Kafka UI | http://localhost:8080 | - |
| Grafana | http://localhost:3000 | admin/admin |
| Prometheus | http://localhost:9090 | - |

### Kafka UI
访问 http://localhost:8080 查看：
- Topics 列表
- Consumer groups
- Messages
- Cluster 信息

### Grafana
1. 访问 http://localhost:3000
2. 使用 admin/admin 登录
3. 浏览预配置的仪表板

### Prometheus
访问 http://localhost:9090 查询指标：
- `ironsys_requests_total`
- `ironsys_cache_hits_total`
- `ironsys_worker_messages_processed_total`

## 运行负载测试

### 使用 Locust

```bash
# 安装 Locust（如果还没有）
pip install locust

# 运行无头模式测试（1000 用户，持续 60 秒）
cd load-tests
locust -f locustfile.py --headless -u 1000 -r 100 -t 60s --host=http://localhost:8001

# 或使用 UI 模式
locust -f locustfile.py --host=http://localhost:8001
# 然后访问 http://localhost:8089
```

### 使用 k6

```bash
# 安装 k6
# macOS: brew install k6
# Ubuntu: sudo snap install k6

# 运行测试
cd load-tests
k6 run k6-test.js
```

## 常见操作

### 重启服务

```bash
make down
make up
```

### 清理所有数据

```bash
make clean
```

### 查看数据库内容

```bash
# 进入 PostgreSQL
make psql

# 然后执行 SQL 查询
SELECT * FROM slots;
SELECT * FROM reservations;
```

### 查看 Redis 缓存

```bash
# 进入 Redis CLI
make redis-cli

# 查看所有键
KEYS *

# 获取特定键的值
GET slot:11111111-1111-1111-1111-111111111111
```

### 监控 Kafka 消费延迟

```bash
make monitor-lag
```

## 故障排除

### 服务启动失败

```bash
# 查看失败服务的日志
docker-compose logs <service-name>

# 例如
docker-compose logs postgres
docker-compose logs kafka
```

### 端口冲突

如果端口已被占用，编辑 `docker-compose.yml` 修改端口映射：

```yaml
services:
  python-api:
    ports:
      - "8001:8000"  # 改为其他端口，如 "8101:8000"
```

### Kafka 连接问题

Kafka 启动较慢，确保等待足够时间（约 30 秒）。检查：

```bash
docker-compose logs kafka
docker-compose logs zookeeper
```

### 数据库迁移未执行

```bash
# 手动运行迁移
make migrate
```

### 内存不足

IronSys 需要约 4-6GB 内存。如果内存不足：

1. 停止其他 Docker 容器
2. 增加 Docker 分配的内存（Docker Desktop 设置）
3. 或者只启动必要的服务：

```bash
# 只启动基础设施
make up-infra

# 然后选择只启动 Python 或 Go 实现
docker-compose up -d python-api python-worker
```

## 下一步

- 阅读 [README.md](README.md) 了解详细架构
- 查看 [PROJECT_STATUS.md](PROJECT_STATUS.md) 了解项目状态
- 探索代码实现：
  - Python API: `python/app/api/main.py`
  - Python Worker: `python/app/worker/consumer.py`
  - 数据库 Schema: `db/migrations/001_init_schema.sql`
- 运行负载测试观察性能表现
- 在 Grafana 中创建自定义仪表板

## 停止服务

```bash
# 停止所有服务（保留数据）
make down

# 完全清理（删除所有数据）
make clean
```

---

祝您使用愉快！如有问题，请查看日志或提交 Issue。
