package main

import (
	"log"

	"github.com/ironsys/reservation/internal/config"
	"github.com/ironsys/reservation/internal/worker"
)

func main() {
	// Load configuration
	cfg := config.Load()

	log.Printf("Starting IronSys Go Worker...")
	log.Printf("Kafka brokers: %v", cfg.KafkaBrokers)
	log.Printf("Kafka topic: %s", cfg.KafkaTopic)
	log.Printf("Kafka group: %s", cfg.KafkaGroupID)

	// Create and start worker
	w := worker.NewReservationWorker(cfg)

	if err := w.Start(); err != nil {
		log.Fatalf("Worker error: %v", err)
	}
}
