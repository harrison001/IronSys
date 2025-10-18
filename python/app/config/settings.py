"""
IronSys Configuration Settings
Centralized configuration using Pydantic Settings
"""
from typing import List
from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    """Application settings loaded from environment variables"""

    # API Configuration
    api_host: str = Field(default="0.0.0.0", env="API_HOST")
    api_port: int = Field(default=8000, env="API_PORT")
    api_workers: int = Field(default=4, env="API_WORKERS")

    # Database Configuration
    database_url: str = Field(..., env="DATABASE_URL")
    db_pool_min_size: int = Field(default=10, env="DB_POOL_MIN_SIZE")
    db_pool_max_size: int = Field(default=50, env="DB_POOL_MAX_SIZE")

    # Redis Configuration
    redis_url: str = Field(..., env="REDIS_URL")
    redis_cache_ttl: int = Field(default=300, env="REDIS_CACHE_TTL")
    redis_swr_ttl: int = Field(default=60, env="REDIS_SWR_TTL")
    redis_pool_max_connections: int = Field(default=50, env="REDIS_POOL_MAX_CONNECTIONS")

    # Kafka Configuration
    kafka_brokers: str = Field(..., env="KAFKA_BROKERS")
    kafka_topic: str = Field(default="reservations", env="KAFKA_TOPIC")
    kafka_dlq_topic: str = Field(default="reservations-dlq", env="KAFKA_DLQ_TOPIC")
    kafka_group_id: str = Field(default="iron-worker", env="KAFKA_GROUP_ID")
    kafka_partitions: int = Field(default=8, env="KAFKA_PARTITIONS")

    # Worker Configuration
    worker_batch_size: int = Field(default=100, env="WORKER_BATCH_SIZE")
    worker_batch_timeout_ms: int = Field(default=1000, env="WORKER_BATCH_TIMEOUT_MS")
    worker_max_retries: int = Field(default=3, env="WORKER_MAX_RETRIES")
    worker_retry_backoff_ms: int = Field(default=1000, env="WORKER_RETRY_BACKOFF_MS")

    # Observability
    metrics_port: int = Field(default=9090, env="METRICS_PORT")
    otlp_endpoint: str = Field(default="", env="OTLP_ENDPOINT")
    log_level: str = Field(default="INFO", env="LOG_LEVEL")

    # Application
    slot_default_capacity: int = Field(default=100, env="SLOT_DEFAULT_CAPACITY")
    idempotency_window_hours: int = Field(default=24, env="IDEMPOTENCY_WINDOW_HOURS")

    class Config:
        env_file = ".env"
        case_sensitive = False

    @property
    def kafka_bootstrap_servers(self) -> List[str]:
        """Parse Kafka brokers into list"""
        return [broker.strip() for broker in self.kafka_brokers.split(",")]


# Global settings instance
settings = Settings()
