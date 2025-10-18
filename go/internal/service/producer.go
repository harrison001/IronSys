package service

import (
	"encoding/json"
	"fmt"
	"log"
	"time"

	"github.com/Shopify/sarama"
	"github.com/ironsys/reservation/internal/config"
	"github.com/ironsys/reservation/internal/models"
)

// ProducerService manages Kafka producer
// Pillar 2: Serialized Writes (single writer per partition via key-based routing)
type ProducerService struct {
	producer sarama.SyncProducer
	cfg      *config.Config
}

// NewProducerService creates a new producer service
func NewProducerService(cfg *config.Config) *ProducerService {
	return &ProducerService{
		cfg: cfg,
	}
}

// Start initializes and starts the Kafka producer
func (s *ProducerService) Start() error {
	config := sarama.NewConfig()
	config.Producer.RequiredAcks = sarama.WaitForAll // Wait for all replicas
	config.Producer.Retry.Max = 3
	config.Producer.Return.Successes = true
	config.Producer.Compression = sarama.CompressionSnappy
	config.Producer.Partitioner = sarama.NewHashPartitioner // Hash-based partitioning

	producer, err := sarama.NewSyncProducer(s.cfg.KafkaBrokers, config)
	if err != nil {
		return fmt.Errorf("failed to create Kafka producer: %w", err)
	}

	s.producer = producer
	log.Printf("Kafka producer started: %v", s.cfg.KafkaBrokers)
	return nil
}

// Stop closes the Kafka producer
func (s *ProducerService) Stop() error {
	if s.producer != nil {
		return s.producer.Close()
	}
	return nil
}

// getPartitionKey generates partition key from slot ID
// Ensures all messages for the same slot go to the same partition
// This enables actor-style single-writer semantics per slot
func (s *ProducerService) getPartitionKey(slotID string) string {
	return fmt.Sprintf("slot:%s", slotID)
}

// SendReservation sends a reservation message to Kafka
// Uses slot_id as partition key for ordered processing
func (s *ProducerService) SendReservation(slotID, userID, idempotencyKey string, metadata map[string]interface{}) (map[string]interface{}, error) {
	if s.producer == nil {
		return nil, fmt.Errorf("producer not started")
	}

	message := models.ReservationMessage{
		SlotID:         slotID,
		UserID:         userID,
		IdempotencyKey: idempotencyKey,
		Metadata:       metadata,
		Timestamp:      time.Now(),
	}

	value, err := json.Marshal(message)
	if err != nil {
		return nil, fmt.Errorf("failed to marshal message: %w", err)
	}

	partitionKey := s.getPartitionKey(slotID)

	msg := &sarama.ProducerMessage{
		Topic: s.cfg.KafkaTopic,
		Key:   sarama.StringEncoder(partitionKey),
		Value: sarama.ByteEncoder(value),
	}

	partition, offset, err := s.producer.SendMessage(msg)
	if err != nil {
		return nil, fmt.Errorf("failed to send message: %w", err)
	}

	log.Printf("Message sent: topic=%s, partition=%d, offset=%d, key=%s",
		s.cfg.KafkaTopic, partition, offset, partitionKey)

	return map[string]interface{}{
		"topic":     s.cfg.KafkaTopic,
		"partition": partition,
		"offset":    offset,
		"timestamp": message.Timestamp,
	}, nil
}

// SendDLQ sends a failed message to Dead Letter Queue
func (s *ProducerService) SendDLQ(originalMessage models.ReservationMessage, errMsg string, retryCount int) error {
	if s.producer == nil {
		return fmt.Errorf("producer not started")
	}

	dlqMessage := models.DLQMessage{
		OriginalMessage: originalMessage,
		Error:           errMsg,
		RetryCount:      retryCount,
		Timestamp:       time.Now(),
	}

	value, err := json.Marshal(dlqMessage)
	if err != nil {
		return fmt.Errorf("failed to marshal DLQ message: %w", err)
	}

	msg := &sarama.ProducerMessage{
		Topic: s.cfg.KafkaDLQTopic,
		Value: sarama.ByteEncoder(value),
	}

	_, _, err = s.producer.SendMessage(msg)
	if err != nil {
		return fmt.Errorf("failed to send DLQ message: %w", err)
	}

	log.Printf("Message sent to DLQ: %s", originalMessage.IdempotencyKey)
	return nil
}

// HealthCheck checks producer health
func (s *ProducerService) HealthCheck() error {
	if s.producer == nil {
		return fmt.Errorf("producer not initialized")
	}
	return nil
}
