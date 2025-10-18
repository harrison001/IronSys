package worker

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/google/uuid"
	"github.com/Shopify/sarama"
	"github.com/ironsys/reservation/internal/config"
	"github.com/ironsys/reservation/internal/models"
	"github.com/ironsys/reservation/internal/service"
)

// ReservationWorker manages Kafka consumer for processing reservations
// Actor-style: each partition is processed by a single worker (single writer semantics)
type ReservationWorker struct {
	consumer sarama.ConsumerGroup
	db       *service.DatabaseService
	cache    *service.CacheService
	producer *service.ProducerService
	cfg      *config.Config
	ctx      context.Context
	cancel   context.CancelFunc
}

// NewReservationWorker creates a new worker
func NewReservationWorker(cfg *config.Config) *ReservationWorker {
	ctx, cancel := context.WithCancel(context.Background())
	return &ReservationWorker{
		cfg:    cfg,
		ctx:    ctx,
		cancel: cancel,
	}
}

// Start initializes services and starts consuming
func (w *ReservationWorker) Start() error {
	log.Println("Starting Reservation Worker...")

	// Initialize services
	w.db = service.NewDatabaseService(w.cfg)
	if err := w.db.Connect(w.ctx); err != nil {
		return fmt.Errorf("failed to connect to database: %w", err)
	}

	w.cache = service.NewCacheService(w.cfg)
	if err := w.cache.Connect(w.ctx); err != nil {
		return fmt.Errorf("failed to connect to cache: %w", err)
	}

	w.producer = service.NewProducerService(w.cfg)
	if err := w.producer.Start(); err != nil {
		return fmt.Errorf("failed to start producer: %w", err)
	}

	// Configure Kafka consumer
	config := sarama.NewConfig()
	config.Consumer.Group.Rebalance.Strategy = sarama.BalanceStrategyRoundRobin
	config.Consumer.Offsets.Initial = sarama.OffsetOldest
	config.Consumer.Return.Errors = true

	consumer, err := sarama.NewConsumerGroup(w.cfg.KafkaBrokers, w.cfg.KafkaGroupID, config)
	if err != nil {
		return fmt.Errorf("failed to create consumer group: %w", err)
	}
	w.consumer = consumer

	log.Printf("Consumer started: group=%s, topic=%s", w.cfg.KafkaGroupID, w.cfg.KafkaTopic)

	// Setup signal handlers
	sigterm := make(chan os.Signal, 1)
	signal.Notify(sigterm, syscall.SIGINT, syscall.SIGTERM)

	// Start consuming
	go w.consume()

	// Wait for termination signal
	<-sigterm
	log.Println("Termination signal received")

	w.Stop()
	return nil
}

// consume starts the consumption loop
func (w *ReservationWorker) consume() {
	handler := &ConsumerGroupHandler{
		worker: w,
	}

	for {
		select {
		case <-w.ctx.Done():
			return
		default:
			topics := []string{w.cfg.KafkaTopic}
			if err := w.consumer.Consume(w.ctx, topics, handler); err != nil {
				log.Printf("Error from consumer: %v", err)
			}
		}
	}
}

// Stop gracefully shuts down the worker
func (w *ReservationWorker) Stop() {
	log.Println("Stopping worker...")

	w.cancel()

	if w.consumer != nil {
		w.consumer.Close()
	}
	if w.producer != nil {
		w.producer.Stop()
	}
	if w.cache != nil {
		w.cache.Close()
	}
	if w.db != nil {
		w.db.Close()
	}

	log.Println("Worker stopped")
}

// processMessage processes a single reservation message
func (w *ReservationWorker) processMessage(ctx context.Context, message *sarama.ConsumerMessage) error {
	var msg models.ReservationMessage
	if err := json.Unmarshal(message.Value, &msg); err != nil {
		return fmt.Errorf("failed to unmarshal message: %w", err)
	}

	log.Printf("Processing reservation: slot=%s, user=%s, partition=%d, offset=%d",
		msg.SlotID, msg.UserID, message.Partition, message.Offset)

	// Retry logic
	maxRetries := w.cfg.WorkerMaxRetries
	for attempt := 0; attempt <= maxRetries; attempt++ {
		if attempt > 0 {
			// Backoff
			backoff := time.Duration(w.cfg.WorkerRetryBackoffMs*attempt) * time.Millisecond
			time.Sleep(backoff)
			log.Printf("Retrying (attempt %d/%d)", attempt, maxRetries)
		}

		// Process the message
		err := w.db.CreateReservation(ctx, &msg)
		if err == nil {
			// Success - refresh cache
			if err := w.refreshSlotCache(ctx, msg.SlotID); err != nil {
				log.Printf("Warning: failed to refresh cache: %v", err)
			}
			return nil
		}

		log.Printf("Processing failed (attempt %d/%d): %v", attempt+1, maxRetries, err)

		// If max retries exceeded, send to DLQ
		if attempt == maxRetries {
			if err := w.producer.SendDLQ(msg, err.Error(), attempt+1); err != nil {
				log.Printf("Failed to send to DLQ: %v", err)
			}
			return fmt.Errorf("max retries exceeded: %w", err)
		}
	}

	return nil
}

// refreshSlotCache refreshes slot data in cache after write
func (w *ReservationWorker) refreshSlotCache(ctx context.Context, slotID string) error {
	slot, err := w.db.GetSlot(ctx, uuid.MustParse(slotID))
	if err != nil {
		return err
	}

	return w.cache.SetSlot(ctx, slot)
}

// ConsumerGroupHandler implements sarama.ConsumerGroupHandler
type ConsumerGroupHandler struct {
	worker *ReservationWorker
}

// Setup is called when the consumer group is being set up
func (h *ConsumerGroupHandler) Setup(sarama.ConsumerGroupSession) error {
	log.Println("Consumer group setup")
	return nil
}

// Cleanup is called when the consumer group is being cleaned up
func (h *ConsumerGroupHandler) Cleanup(sarama.ConsumerGroupSession) error {
	log.Println("Consumer group cleanup")
	return nil
}

// ConsumeClaim processes messages from a partition
func (h *ConsumerGroupHandler) ConsumeClaim(session sarama.ConsumerGroupSession, claim sarama.ConsumerGroupClaim) error {
	log.Printf("Started consuming partition %d", claim.Partition())

	for {
		select {
		case <-session.Context().Done():
			return nil
		case message := <-claim.Messages():
			if message == nil {
				return nil
			}

			// Process message
			if err := h.worker.processMessage(session.Context(), message); err != nil {
				log.Printf("Error processing message: %v", err)
				// Continue processing other messages
			}

			// Mark message as consumed
			session.MarkMessage(message, "")
		}
	}
}
