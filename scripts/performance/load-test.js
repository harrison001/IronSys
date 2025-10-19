/**
 * IronSys Load Testing Script (k6)
 *
 * Usage:
 *   k6 run scripts/performance/load-test.js
 *
 * Environment variables:
 *   API_BASE_URL - Base URL for API (default: http://localhost:8000)
 *   TEST_DURATION - Duration of steady state (default: 5m)
 *   TARGET_RPS - Target requests per second (default: 1000)
 */

import http from 'k6/http';
import { check, group, sleep } from 'k6';
import { Counter, Rate, Trend } from 'k6/metrics';

// Custom metrics
const reservationCounter = new Counter('reservations_created');
const reservationErrors = new Counter('reservation_errors');
const slotReads = new Counter('slot_reads');
const cacheHitRate = new Rate('cache_hit_rate');
const reservationLatency = new Trend('reservation_latency');
const slotReadLatency = new Trend('slot_read_latency');

// Configuration
const API_BASE_URL = __ENV.API_BASE_URL || 'http://localhost:8000';
const TEST_DURATION = __ENV.TEST_DURATION || '5m';
const TARGET_RPS = parseInt(__ENV.TARGET_RPS || '1000');

// Test stages
export const options = {
  stages: [
    // Ramp up
    { duration: '2m', target: TARGET_RPS / 2 },

    // Steady state
    { duration: TEST_DURATION, target: TARGET_RPS },

    // Peak load
    { duration: '2m', target: TARGET_RPS * 1.5 },
    { duration: '3m', target: TARGET_RPS * 1.5 },

    // Spike test
    { duration: '30s', target: TARGET_RPS * 3 },
    { duration: '1m', target: TARGET_RPS },

    // Ramp down
    { duration: '2m', target: 0 },
  ],

  // Performance thresholds
  thresholds: {
    // Overall HTTP metrics
    'http_req_duration': [
      'p(95)<500',   // 95% of requests should complete within 500ms
      'p(99)<1000',  // 99% of requests should complete within 1s
    ],
    'http_req_failed': ['rate<0.01'],  // Error rate should be < 1%

    // Custom metrics
    'reservation_latency': ['p(95)<500', 'p(99)<1000'],
    'slot_read_latency': ['p(95)<200', 'p(99)<500'],
    'cache_hit_rate': ['rate>0.7'],  // Cache hit rate > 70%
  },

  // Test metadata
  tags: {
    test_type: 'load_test',
    environment: 'performance',
  },
};

// Test data generators
function generateUserId() {
  return `user-${Math.floor(Math.random() * 10000)}`;
}

function generateSlotId() {
  // Use a smaller pool for higher cache hit rate
  return `slot-${Math.floor(Math.random() * 100)}`;
}

function generateIdempotencyKey() {
  return `${__VU}-${__ITER}-${Date.now()}`;
}

// Test scenarios
export default function() {
  // 80% reads, 20% writes (typical workload)
  const isWrite = Math.random() < 0.2;

  if (isWrite) {
    testReservation();
  } else {
    testSlotRead();
  }

  // Small random sleep to simulate user think time
  sleep(Math.random() * 0.1);
}

function testReservation() {
  group('Create Reservation', () => {
    const url = `${API_BASE_URL}/reserve`;
    const payload = JSON.stringify({
      user_id: generateUserId(),
      slot_id: generateSlotId(),
    });

    const params = {
      headers: {
        'Content-Type': 'application/json',
        'Idempotency-Key': generateIdempotencyKey(),
      },
      tags: { name: 'CreateReservation' },
    };

    const startTime = Date.now();
    const response = http.post(url, payload, params);
    const duration = Date.now() - startTime;

    reservationLatency.add(duration);

    const success = check(response, {
      'status is 202': (r) => r.status === 202,
      'response has id': (r) => {
        try {
          const body = JSON.parse(r.body);
          return body.id !== undefined;
        } catch {
          return false;
        }
      },
      'response time < 1s': (r) => r.timings.duration < 1000,
    });

    if (success) {
      reservationCounter.add(1);
    } else {
      reservationErrors.add(1);
    }
  });
}

function testSlotRead() {
  group('Read Slot', () => {
    const slotId = generateSlotId();
    const url = `${API_BASE_URL}/slots/${slotId}`;

    const params = {
      tags: { name: 'ReadSlot' },
    };

    const startTime = Date.now();
    const response = http.get(url, params);
    const duration = Date.now() - startTime;

    slotReadLatency.add(duration);
    slotReads.add(1);

    check(response, {
      'status is 200': (r) => r.status === 200,
      'response has slot data': (r) => {
        try {
          const body = JSON.parse(r.body);
          return body.id !== undefined && body.capacity !== undefined;
        } catch {
          return false;
        }
      },
      'response time < 500ms': (r) => r.timings.duration < 500,
    });

    // Track cache hits
    try {
      const body = JSON.parse(response.body);
      if (body.from_cache) {
        cacheHitRate.add(1);
      } else {
        cacheHitRate.add(0);
      }
    } catch {
      cacheHitRate.add(0);
    }
  });
}

// Health check before test starts
export function setup() {
  const healthUrl = `${API_BASE_URL}/health`;
  const response = http.get(healthUrl);

  check(response, {
    'health check passed': (r) => r.status === 200,
  });

  if (response.status !== 200) {
    throw new Error('Service health check failed');
  }

  console.log('Service is healthy, starting load test...');
}

// Summary at test end
export function handleSummary(data) {
  return {
    'stdout': textSummary(data, { indent: ' ', enableColors: true }),
    'summary.json': JSON.stringify(data),
  };
}

function textSummary(data, options) {
  const indent = options.indent || '';
  const colors = options.enableColors || false;

  let output = '\n';
  output += `${indent}=== Load Test Summary ===\n\n`;

  // Duration
  output += `${indent}Test Duration: ${formatDuration(data.state.testRunDurationMs)}\n`;

  // Request stats
  const httpReqs = data.metrics.http_reqs;
  if (httpReqs) {
    output += `${indent}Total Requests: ${httpReqs.values.count}\n`;
    output += `${indent}Request Rate: ${httpReqs.values.rate.toFixed(2)} req/s\n`;
  }

  // Latency stats
  const httpDuration = data.metrics.http_req_duration;
  if (httpDuration) {
    output += `${indent}\nLatency:\n`;
    output += `${indent}  P50: ${httpDuration.values['p(50)'].toFixed(2)}ms\n`;
    output += `${indent}  P95: ${httpDuration.values['p(95)'].toFixed(2)}ms\n`;
    output += `${indent}  P99: ${httpDuration.values['p(99)'].toFixed(2)}ms\n`;
    output += `${indent}  Max: ${httpDuration.values.max.toFixed(2)}ms\n`;
  }

  // Error rate
  const httpFailed = data.metrics.http_req_failed;
  if (httpFailed) {
    const errorRate = (httpFailed.values.rate * 100).toFixed(2);
    output += `${indent}\nError Rate: ${errorRate}%\n`;
  }

  // Custom metrics
  const cacheHit = data.metrics.cache_hit_rate;
  if (cacheHit) {
    const hitRate = (cacheHit.values.rate * 100).toFixed(2);
    output += `${indent}Cache Hit Rate: ${hitRate}%\n`;
  }

  output += '\n';
  return output;
}

function formatDuration(ms) {
  const seconds = Math.floor(ms / 1000);
  const minutes = Math.floor(seconds / 60);
  const remainingSeconds = seconds % 60;

  if (minutes > 0) {
    return `${minutes}m ${remainingSeconds}s`;
  }
  return `${seconds}s`;
}
