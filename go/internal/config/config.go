package config

import (
	"os"
	"strconv"
	"strings"
)

// Config holds application configuration
type Config struct {
	// API Configuration
	APIHost string
	APIPort string

	// Database Configuration
	DatabaseURL    string
	DBPoolMinSize  int
	DBPoolMaxSize  int

	// Redis Configuration
	RedisURL               string
	RedisCacheTTL          int
	RedisSWRTTL            int
	RedisPoolMaxConnections int

	// Kafka Configuration
	KafkaBrokers   []string
	KafkaTopic     string
	KafkaDLQTopic  string
	KafkaGroupID   string
	KafkaPartitions int

	// Worker Configuration
	WorkerBatchSize      int
	WorkerBatchTimeoutMs int
	WorkerMaxRetries     int
	WorkerRetryBackoffMs int

	// Observability
	MetricsPort  string
	OTLPEndpoint string
	LogLevel     string

	// Application
	SlotDefaultCapacity     int
	IdempotencyWindowHours  int
}

// Load loads configuration from environment variables
func Load() *Config {
	return &Config{
		// API
		APIHost: getEnv("API_HOST", "0.0.0.0"),
		APIPort: getEnv("API_PORT", "8000"),

		// Database
		DatabaseURL:   getEnv("DATABASE_URL", "postgresql://dev:dev@localhost:5432/ironsys"),
		DBPoolMinSize: getEnvAsInt("DB_POOL_MIN_SIZE", 10),
		DBPoolMaxSize: getEnvAsInt("DB_POOL_MAX_SIZE", 50),

		// Redis
		RedisURL:                getEnv("REDIS_URL", "redis://localhost:6379/0"),
		RedisCacheTTL:           getEnvAsInt("REDIS_CACHE_TTL", 300),
		RedisSWRTTL:             getEnvAsInt("REDIS_SWR_TTL", 60),
		RedisPoolMaxConnections: getEnvAsInt("REDIS_POOL_MAX_CONNECTIONS", 50),

		// Kafka
		KafkaBrokers:    strings.Split(getEnv("KAFKA_BROKERS", "localhost:9092"), ","),
		KafkaTopic:      getEnv("KAFKA_TOPIC", "reservations"),
		KafkaDLQTopic:   getEnv("KAFKA_DLQ_TOPIC", "reservations-dlq"),
		KafkaGroupID:    getEnv("KAFKA_GROUP_ID", "iron-worker-go"),
		KafkaPartitions: getEnvAsInt("KAFKA_PARTITIONS", 8),

		// Worker
		WorkerBatchSize:      getEnvAsInt("WORKER_BATCH_SIZE", 100),
		WorkerBatchTimeoutMs: getEnvAsInt("WORKER_BATCH_TIMEOUT_MS", 1000),
		WorkerMaxRetries:     getEnvAsInt("WORKER_MAX_RETRIES", 3),
		WorkerRetryBackoffMs: getEnvAsInt("WORKER_RETRY_BACKOFF_MS", 1000),

		// Observability
		MetricsPort:  getEnv("METRICS_PORT", "9090"),
		OTLPEndpoint: getEnv("OTLP_ENDPOINT", ""),
		LogLevel:     getEnv("LOG_LEVEL", "INFO"),

		// Application
		SlotDefaultCapacity:    getEnvAsInt("SLOT_DEFAULT_CAPACITY", 100),
		IdempotencyWindowHours: getEnvAsInt("IDEMPOTENCY_WINDOW_HOURS", 24),
	}
}

func getEnv(key, defaultValue string) string {
	value := os.Getenv(key)
	if value == "" {
		return defaultValue
	}
	return value
}

func getEnvAsInt(key string, defaultValue int) int {
	valueStr := os.Getenv(key)
	if valueStr == "" {
		return defaultValue
	}
	value, err := strconv.Atoi(valueStr)
	if err != nil {
		return defaultValue
	}
	return value
}
