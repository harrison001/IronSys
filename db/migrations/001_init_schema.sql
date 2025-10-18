-- Iron Systems Database Schema
-- Four Pillars: Parallel Reads, Serialized Writes, Read/Write Separation, Async State

-- Create extension for UUID support
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Slots table: represents time slots with capacity
CREATE TABLE IF NOT EXISTS slots (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(255) NOT NULL,
    start_time TIMESTAMP NOT NULL,
    end_time TIMESTAMP NOT NULL,
    capacity INTEGER NOT NULL DEFAULT 100,
    reserved_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
    CONSTRAINT valid_capacity CHECK (capacity > 0),
    CONSTRAINT valid_reserved CHECK (reserved_count >= 0 AND reserved_count <= capacity),
    CONSTRAINT valid_time_range CHECK (end_time > start_time)
);

-- Index for querying slots by time
CREATE INDEX idx_slots_time ON slots(start_time, end_time);

-- Reservations table: records of user reservations
CREATE TABLE IF NOT EXISTS reservations (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    slot_id UUID NOT NULL REFERENCES slots(id) ON DELETE CASCADE,
    user_id UUID NOT NULL,
    idempotency_key VARCHAR(255) NOT NULL,
    status VARCHAR(50) NOT NULL DEFAULT 'confirmed',
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
    metadata JSONB,
    CONSTRAINT unique_user_slot UNIQUE(user_id, slot_id),
    CONSTRAINT unique_idempotency_key UNIQUE(idempotency_key)
);

-- Indexes for reservations
CREATE INDEX idx_reservations_slot ON reservations(slot_id);
CREATE INDEX idx_reservations_user ON reservations(user_id);
CREATE INDEX idx_reservations_idempotency ON reservations(idempotency_key);
CREATE INDEX idx_reservations_created ON reservations(created_at);

-- Event log table for audit and replay (outbox pattern)
CREATE TABLE IF NOT EXISTS event_log (
    id BIGSERIAL PRIMARY KEY,
    event_type VARCHAR(100) NOT NULL,
    aggregate_id UUID NOT NULL,
    payload JSONB NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    processed_at TIMESTAMP,
    version INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX idx_event_log_aggregate ON event_log(aggregate_id, version);
CREATE INDEX idx_event_log_created ON event_log(created_at);
CREATE INDEX idx_event_log_processed ON event_log(processed_at) WHERE processed_at IS NULL;

-- Dead letter queue table for failed messages
CREATE TABLE IF NOT EXISTS dlq_messages (
    id BIGSERIAL PRIMARY KEY,
    topic VARCHAR(255) NOT NULL,
    partition INTEGER NOT NULL,
    offset BIGINT NOT NULL,
    key TEXT,
    value JSONB NOT NULL,
    headers JSONB,
    error_message TEXT NOT NULL,
    retry_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    last_retry_at TIMESTAMP,
    resolved_at TIMESTAMP
);

CREATE INDEX idx_dlq_messages_topic ON dlq_messages(topic);
CREATE INDEX idx_dlq_messages_created ON dlq_messages(created_at);
CREATE INDEX idx_dlq_messages_resolved ON dlq_messages(resolved_at) WHERE resolved_at IS NULL;

-- Function to update updated_at timestamp
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

-- Triggers for auto-updating updated_at
CREATE TRIGGER update_slots_updated_at BEFORE UPDATE ON slots
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_reservations_updated_at BEFORE UPDATE ON reservations
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- Insert some seed data for testing
INSERT INTO slots (id, name, start_time, end_time, capacity) VALUES
    ('11111111-1111-1111-1111-111111111111', 'Morning Slot', NOW() + INTERVAL '1 day', NOW() + INTERVAL '1 day 2 hours', 100),
    ('22222222-2222-2222-2222-222222222222', 'Afternoon Slot', NOW() + INTERVAL '1 day 4 hours', NOW() + INTERVAL '1 day 6 hours', 100),
    ('33333333-3333-3333-3333-333333333333', 'Evening Slot', NOW() + INTERVAL '1 day 8 hours', NOW() + INTERVAL '1 day 10 hours', 100)
ON CONFLICT (id) DO NOTHING;

-- Grant permissions
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO dev;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO dev;
