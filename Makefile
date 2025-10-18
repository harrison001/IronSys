.PHONY: help up down logs clean test-python test-go lint-python lint-go bench migrate

# Default target
help:
	@echo "IronSys - From Locks to Actors"
	@echo "================================"
	@echo "Available commands:"
	@echo "  make up              - Start all services (Docker Compose)"
	@echo "  make down            - Stop all services"
	@echo "  make logs            - Tail logs from all services"
	@echo "  make clean           - Remove all containers, volumes, and data"
	@echo "  make migrate         - Run database migrations"
	@echo "  make test-python     - Run Python tests"
	@echo "  make test-go         - Run Go tests"
	@echo "  make lint-python     - Lint Python code"
	@echo "  make lint-go         - Lint Go code"
	@echo "  make bench           - Run load tests"
	@echo "  make ps              - Show running containers"
	@echo "  make python-shell    - Open Python API shell"
	@echo "  make go-shell        - Open Go API shell"

# Start all services
up:
	@echo "Starting IronSys services..."
	docker-compose up -d
	@echo "Waiting for services to be healthy..."
	@sleep 10
	@echo "Services started! Access points:"
	@echo "  - Python API: http://localhost:8001"
	@echo "  - Go API: http://localhost:8002"
	@echo "  - Kafka UI: http://localhost:8080"
	@echo "  - Grafana: http://localhost:3000 (admin/admin)"
	@echo "  - Prometheus: http://localhost:9090"

# Start infrastructure only (no apps)
up-infra:
	docker-compose up -d postgres redis kafka zookeeper prometheus grafana
	@echo "Infrastructure services started"

# Stop all services
down:
	docker-compose down

# Tail logs
logs:
	docker-compose logs -f

# Show running containers
ps:
	docker-compose ps

# Clean everything
clean:
	docker-compose down -v --remove-orphans
	rm -rf data/
	@echo "Cleaned all containers and volumes"

# Run database migrations
migrate:
	@echo "Running database migrations..."
	docker-compose exec postgres psql -U dev -d ironsys -f /docker-entrypoint-initdb.d/001_init_schema.sql
	@echo "Migrations complete"

# Python tests
test-python:
	cd python && pytest tests/ -v --cov=app --cov-report=html

# Go tests
test-go:
	cd go && go test -v -race -cover ./...

# Lint Python
lint-python:
	cd python && flake8 app/ tests/
	cd python && black --check app/ tests/
	cd python && mypy app/

# Lint Go
lint-go:
	cd go && golangci-lint run ./...

# Format Python code
format-python:
	cd python && black app/ tests/
	cd python && isort app/ tests/

# Format Go code
format-go:
	cd go && go fmt ./...
	cd go && goimports -w .

# Run benchmarks
bench:
	@echo "Running load tests..."
	cd load-tests && locust -f locustfile.py --headless -u 1000 -r 100 -t 60s --host=http://localhost:8001

# Python shell
python-shell:
	docker-compose exec python-api /bin/bash

# Go shell
go-shell:
	docker-compose exec go-api /bin/sh

# Create Kafka topics
create-topics:
	docker-compose exec kafka kafka-topics --create --if-not-exists --bootstrap-server localhost:9092 --replication-factor 1 --partitions 8 --topic reservations
	docker-compose exec kafka kafka-topics --create --if-not-exists --bootstrap-server localhost:9092 --replication-factor 1 --partitions 1 --topic reservations-dlq
	@echo "Topics created"

# List Kafka topics
list-topics:
	docker-compose exec kafka kafka-topics --list --bootstrap-server localhost:9092

# Reset Kafka consumer group
reset-consumer-group:
	docker-compose exec kafka kafka-consumer-groups --bootstrap-server localhost:9092 --group iron-worker-python --reset-offsets --to-earliest --all-topics --execute
	docker-compose exec kafka kafka-topics --bootstrap-server localhost:9092 --group iron-worker-go --reset-offsets --to-earliest --all-topics --execute

# Monitor Kafka lag
monitor-lag:
	docker-compose exec kafka kafka-consumer-groups --bootstrap-server localhost:9092 --describe --all-groups

# Redis CLI
redis-cli:
	docker-compose exec redis redis-cli

# Postgres CLI
psql:
	docker-compose exec postgres psql -U dev -d ironsys

# Build Python images
build-python:
	cd python && docker build -t ironsys-python-api:latest -f Dockerfile.api .
	cd python && docker build -t ironsys-python-worker:latest -f Dockerfile.worker .

# Build Go images
build-go:
	cd go && docker build -t ironsys-go-api:latest -f Dockerfile.api .
	cd go && docker build -t ironsys-go-worker:latest -f Dockerfile.worker .

# Rebuild and restart
rebuild: down build-python build-go up

# Install Python dependencies locally
install-python:
	cd python && pip install -r requirements.txt

# Install Go dependencies
install-go:
	cd go && go mod download

# Full setup (first time)
setup: up-infra
	@sleep 15
	make create-topics
	make migrate
	@echo "Setup complete! Run 'make up' to start all services"
