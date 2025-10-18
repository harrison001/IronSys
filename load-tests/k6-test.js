/**
 * IronSys k6 Load Test
 * Alternative to Locust using k6
 */
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate, Trend, Counter } from 'k6/metrics';

// Custom metrics
const errorRate = new Rate('errors');
const cacheHitRate = new Rate('cache_hits');
const reservationSuccessRate = new Rate('reservation_success');
const readLatency = new Trend('read_latency');
const writeLatency = new Trend('write_latency');
const reservationsCreated = new Counter('reservations_created');

// Test configuration
export const options = {
  stages: [
    { duration: '30s', target: 100 },   // Ramp up to 100 users
    { duration: '1m', target: 500 },    // Ramp up to 500 users
    { duration: '3m', target: 1000 },   // Ramp up to 1000 users
    { duration: '2m', target: 1000 },   // Stay at 1000 users
    { duration: '30s', target: 0 },     // Ramp down
  ],
  thresholds: {
    'http_req_duration': ['p(95)<250', 'p(99)<500'],
    'http_req_failed': ['rate<0.01'],
    'errors': ['rate<0.05'],
    'cache_hits': ['rate>0.8'],
  },
};

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8001';

const SLOT_IDS = [
  '11111111-1111-1111-1111-111111111111',
  '22222222-2222-2222-2222-222222222222',
  '33333333-3333-3333-3333-333333333333',
];

function randomSlotId() {
  return SLOT_IDS[Math.floor(Math.random() * SLOT_IDS.length)];
}

function generateUUID() {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function(c) {
    const r = Math.random() * 16 | 0;
    const v = c === 'x' ? r : (r & 0x3 | 0x8);
    return v.toString(16);
  });
}

export default function () {
  // 80% reads, 20% writes
  const isRead = Math.random() < 0.8;

  if (isRead) {
    // Read path: GET /slots/{id}
    const slotId = randomSlotId();
    const startTime = Date.now();

    const res = http.get(`${BASE_URL}/slots/${slotId}`, {
      tags: { name: 'GetSlot' },
    });

    const duration = Date.now() - startTime;
    readLatency.add(duration);

    const success = check(res, {
      'status is 200': (r) => r.status === 200,
      'has slot data': (r) => {
        try {
          const body = JSON.parse(r.body);
          return body.id && body.capacity !== undefined;
        } catch {
          return false;
        }
      },
    });

    if (!success) {
      errorRate.add(1);
    } else {
      errorRate.add(0);

      // Check if from cache
      try {
        const body = JSON.parse(res.body);
        if (body.from_cache) {
          cacheHitRate.add(1);
        } else {
          cacheHitRate.add(0);
        }
      } catch {}
    }

  } else {
    // Write path: POST /reserve
    const slotId = randomSlotId();
    const userId = generateUUID();

    const payload = JSON.stringify({
      slot_id: slotId,
      user_id: userId,
    });

    const startTime = Date.now();

    const res = http.post(`${BASE_URL}/reserve`, payload, {
      headers: { 'Content-Type': 'application/json' },
      tags: { name: 'ReserveSlot' },
    });

    const duration = Date.now() - startTime;
    writeLatency.add(duration);

    const success = check(res, {
      'status is 202': (r) => r.status === 202 || r.status === 409,
      'has reservation data': (r) => {
        if (r.status === 202) {
          try {
            const body = JSON.parse(r.body);
            return body.id && body.status === 'pending';
          } catch {
            return false;
          }
        }
        return true; // 409 is expected (duplicate/full)
      },
    });

    if (!success) {
      errorRate.add(1);
      reservationSuccessRate.add(0);
    } else {
      errorRate.add(0);
      if (res.status === 202) {
        reservationSuccessRate.add(1);
        reservationsCreated.add(1);
      } else {
        reservationSuccessRate.add(0);
      }
    }
  }

  sleep(0.1 + Math.random() * 0.4); // 0.1-0.5s think time
}

export function handleSummary(data) {
  return {
    'stdout': textSummary(data, { indent: ' ', enableColors: true }),
    'summary.json': JSON.stringify(data),
  };
}

function textSummary(data, options) {
  const { metrics, root_group } = data;

  let summary = '\n' + '='.repeat(60) + '\n';
  summary += 'IronSys k6 Load Test Summary\n';
  summary += '='.repeat(60) + '\n\n';

  summary += `Total Requests: ${metrics.http_reqs.values.count}\n`;
  summary += `Request Rate: ${metrics.http_reqs.values.rate.toFixed(2)} req/s\n`;
  summary += `Failed Requests: ${(metrics.http_req_failed.values.rate * 100).toFixed(2)}%\n\n`;

  summary += 'Response Times:\n';
  summary += `  Average: ${metrics.http_req_duration.values.avg.toFixed(2)}ms\n`;
  summary += `  Median: ${metrics.http_req_duration.values.med.toFixed(2)}ms\n`;
  summary += `  P95: ${metrics.http_req_duration.values['p(95)'].toFixed(2)}ms\n`;
  summary += `  P99: ${metrics.http_req_duration.values['p(99)'].toFixed(2)}ms\n\n`;

  summary += 'Custom Metrics:\n';
  summary += `  Error Rate: ${(metrics.errors.values.rate * 100).toFixed(2)}%\n`;
  summary += `  Cache Hit Rate: ${(metrics.cache_hits.values.rate * 100).toFixed(2)}%\n`;
  summary += `  Reservations Created: ${metrics.reservations_created.values.count}\n`;
  summary += `  Reservation Success Rate: ${(metrics.reservation_success.values.rate * 100).toFixed(2)}%\n\n`;

  summary += '='.repeat(60) + '\n';

  return summary;
}
