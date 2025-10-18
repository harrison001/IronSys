package main

import (
	"context"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/ironsys/reservation/internal/api"
	"github.com/ironsys/reservation/internal/config"
	"github.com/ironsys/reservation/internal/service"
)

func main() {
	// Load configuration
	cfg := config.Load()

	// Set Gin mode based on log level
	if cfg.LogLevel == "DEBUG" {
		gin.SetMode(gin.DebugMode)
	} else {
		gin.SetMode(gin.ReleaseMode)
	}

	ctx := context.Background()

	// Initialize services
	log.Println("Initializing services...")

	db := service.NewDatabaseService(cfg)
	if err := db.Connect(ctx); err != nil {
		log.Fatalf("Failed to connect to database: %v", err)
	}
	defer db.Close()

	cache := service.NewCacheService(cfg)
	if err := cache.Connect(ctx); err != nil {
		log.Fatalf("Failed to connect to cache: %v", err)
	}
	defer cache.Close()

	producer := service.NewProducerService(cfg)
	if err := producer.Start(); err != nil {
		log.Fatalf("Failed to start producer: %v", err)
	}
	defer producer.Stop()

	// Create API handler
	handler := api.NewHandler(db, cache, producer)

	// Setup Gin router
	r := gin.New()

	// Global middleware
	r.Use(gin.Logger())
	r.Use(gin.Recovery())
	r.Use(api.CORSMiddleware())

	// Routes without rate limiting
	r.GET("/", handler.Root)
	r.GET("/health", handler.HealthCheck)
	r.GET("/metrics", handler.Metrics())

	// Routes with rate limiting
	protected := r.Group("/")
	protected.Use(handler.RateLimitMiddleware())
	{
		protected.POST("/reserve", handler.ReserveSlot)
		protected.GET("/slots/:id", handler.GetSlot)
	}

	// Start server
	addr := fmt.Sprintf("%s:%s", cfg.APIHost, cfg.APIPort)
	log.Printf("Starting IronSys Go API server on %s", addr)

	// Graceful shutdown
	srv := &http.Server{
		Addr:    addr,
		Handler: r,
	}

	// Start server in goroutine
	go func() {
		if err := r.Run(addr); err != nil {
			log.Fatalf("Failed to start server: %v", err)
		}
	}()

	// Wait for interrupt signal
	quit := make(chan os.Signal, 1)
	signal.Notify(quit, syscall.SIGINT, syscall.SIGTERM)
	<-quit

	log.Println("Shutting down server...")

	// Graceful shutdown with timeout
	shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	if err := srv.Shutdown(shutdownCtx); err != nil {
		log.Printf("Server forced to shutdown: %v", err)
	}

	log.Println("Server stopped")
}
