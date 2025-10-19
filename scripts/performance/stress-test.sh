#!/bin/bash
# IronSys Stress Testing Script
# Tests system behavior under extreme load

set -e

# Configuration
API_BASE_URL="${API_BASE_URL:-http://localhost:8000}"
DURATION="${DURATION:-300}"  # 5 minutes
CONCURRENT_USERS="${CONCURRENT_USERS:-1000}"
REQUESTS_PER_USER="${REQUESTS_PER_USER:-100}"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

log_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Check prerequisites
check_prerequisites() {
    log_info "Checking prerequisites..."

    if ! command -v curl &> /dev/null; then
        log_error "curl is required but not installed"
        exit 1
    fi

    if ! command -v ab &> /dev/null && ! command -v wrk &> /dev/null; then
        log_error "Apache Bench (ab) or wrk is required"
        exit 1
    fi

    log_info "Prerequisites check passed"
}

# Health check
health_check() {
    log_info "Performing health check..."

    response=$(curl -s -o /dev/null -w "%{http_code}" "${API_BASE_URL}/health")

    if [ "$response" -eq 200 ]; then
        log_info "Health check passed (HTTP $response)"
    else
        log_error "Health check failed (HTTP $response)"
        exit 1
    fi
}

# Stress test using Apache Bench
stress_test_ab() {
    log_info "Starting stress test with Apache Bench..."

    local total_requests=$((CONCURRENT_USERS * REQUESTS_PER_USER))

    log_info "Configuration:"
    log_info "  API URL: ${API_BASE_URL}"
    log_info "  Concurrent users: ${CONCURRENT_USERS}"
    log_info "  Requests per user: ${REQUESTS_PER_USER}"
    log_info "  Total requests: ${total_requests}"

    # Test slot reads
    log_info "Testing slot reads..."
    ab -n "${total_requests}" \
       -c "${CONCURRENT_USERS}" \
       -k \
       -H "Accept: application/json" \
       "${API_BASE_URL}/slots/550e8400-e29b-41d4-a716-446655440000" \
       2>&1 | tee stress-test-reads.log

    # Test reservations (POST)
    log_info "Testing reservation creation..."

    # Create test payload
    cat > /tmp/reservation-payload.json <<EOF
{
  "user_id": "load-test-user",
  "slot_id": "550e8400-e29b-41d4-a716-446655440000"
}
EOF

    ab -n "${total_requests}" \
       -c "${CONCURRENT_USERS}" \
       -k \
       -H "Content-Type: application/json" \
       -H "Idempotency-Key: stress-test-\$(date +%s)" \
       -p /tmp/reservation-payload.json \
       "${API_BASE_URL}/reserve" \
       2>&1 | tee stress-test-writes.log

    rm -f /tmp/reservation-payload.json

    log_info "Stress test completed"
}

# Stress test using wrk
stress_test_wrk() {
    log_info "Starting stress test with wrk..."

    log_info "Configuration:"
    log_info "  API URL: ${API_BASE_URL}"
    log_info "  Duration: ${DURATION}s"
    log_info "  Concurrent connections: ${CONCURRENT_USERS}"
    log_info "  Threads: $(nproc)"

    # Test slot reads
    log_info "Testing slot reads..."
    wrk -t "$(nproc)" \
        -c "${CONCURRENT_USERS}" \
        -d "${DURATION}s" \
        --latency \
        "${API_BASE_URL}/slots/550e8400-e29b-41d4-a716-446655440000" \
        2>&1 | tee stress-test-reads-wrk.log

    # Test reservations (POST)
    log_info "Testing reservation creation..."

    # Create Lua script for POST requests
    cat > /tmp/post-script.lua <<'EOF'
wrk.method = "POST"
wrk.headers["Content-Type"] = "application/json"
wrk.headers["Idempotency-Key"] = function()
    return string.format("wrk-%d-%d", os.time(), math.random(1000000))
end

wrk.body = '{"user_id": "load-test-user", "slot_id": "550e8400-e29b-41d4-a716-446655440000"}'
EOF

    wrk -t "$(nproc)" \
        -c "${CONCURRENT_USERS}" \
        -d "${DURATION}s" \
        --latency \
        -s /tmp/post-script.lua \
        "${API_BASE_URL}/reserve" \
        2>&1 | tee stress-test-writes-wrk.log

    rm -f /tmp/post-script.lua

    log_info "Stress test completed"
}

# Memory stress test
memory_stress_test() {
    log_info "Starting memory stress test..."

    # Make many concurrent requests to fill cache
    local num_requests=10000

    log_info "Making ${num_requests} unique slot requests to stress cache..."

    for i in $(seq 1 "${num_requests}"); do
        # Use different slot IDs to avoid cache hits
        slot_id=$(uuidgen 2>/dev/null || echo "550e8400-e29b-41d4-a716-$(printf '%012d' $i)")
        curl -s "${API_BASE_URL}/slots/${slot_id}" > /dev/null &

        # Limit concurrency
        if (( i % 100 == 0 )); then
            wait
            log_info "  Progress: ${i}/${num_requests}"
        fi
    done

    wait
    log_info "Memory stress test completed"
}

# Connection pool stress test
connection_stress_test() {
    log_info "Starting connection pool stress test..."

    # Make many slow concurrent requests
    local num_requests=100

    log_info "Making ${num_requests} concurrent long-running requests..."

    for i in $(seq 1 "${num_requests}"); do
        curl -s --max-time 30 "${API_BASE_URL}/slots/550e8400-e29b-41d4-a716-446655440000" > /dev/null &
    done

    wait
    log_info "Connection pool stress test completed"
}

# Rate limiter stress test
rate_limiter_stress_test() {
    log_info "Starting rate limiter stress test..."

    # Make requests to trigger rate limiting
    local num_requests=1000

    log_info "Making ${num_requests} rapid requests from same IP..."

    local success=0
    local rate_limited=0

    for i in $(seq 1 "${num_requests}"); do
        response=$(curl -s -o /dev/null -w "%{http_code}" "${API_BASE_URL}/slots/550e8400-e29b-41d4-a716-446655440000")

        if [ "$response" -eq 200 ]; then
            ((success++))
        elif [ "$response" -eq 429 ]; then
            ((rate_limited++))
        fi

        if (( i % 100 == 0 )); then
            log_info "  Progress: ${i}/${num_requests} (Success: ${success}, Rate-limited: ${rate_limited})"
        fi
    done

    log_info "Rate limiter stress test completed"
    log_info "  Success: ${success}"
    log_info "  Rate-limited: ${rate_limited}"
}

# Analyze results
analyze_results() {
    log_info "Analyzing results..."

    if [ -f stress-test-reads.log ]; then
        log_info "Read performance:"
        grep -E "Requests per second|Time per request|Transfer rate" stress-test-reads.log || true
    fi

    if [ -f stress-test-writes.log ]; then
        log_info "Write performance:"
        grep -E "Requests per second|Time per request|Failed requests" stress-test-writes.log || true
    fi
}

# Cleanup
cleanup() {
    log_info "Cleaning up..."
    # Add cleanup tasks here
}

# Main execution
main() {
    log_info "=== IronSys Stress Test Suite ==="

    check_prerequisites
    health_check

    # Run stress tests
    if command -v wrk &> /dev/null; then
        stress_test_wrk
    elif command -v ab &> /dev/null; then
        stress_test_ab
    fi

    memory_stress_test
    connection_stress_test
    rate_limiter_stress_test

    analyze_results
    cleanup

    log_info "=== Stress test suite completed ==="
}

# Trap errors
trap 'log_error "Test failed at line $LINENO"' ERR
trap cleanup EXIT

# Run main
main "$@"
