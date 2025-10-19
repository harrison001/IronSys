"""
Rate Limiter Performance Benchmarks
Tests rate limiter throughput and latency
"""
import asyncio
import time
from typing import Dict
import pytest

from app.services.rate_limiter import RateLimiter, TokenBucket


class BenchmarkResults:
    """Store and report benchmark results"""

    def __init__(self):
        self.results: Dict[str, Dict[str, float]] = {}

    def add(self, test_name: str, duration: float, operations: int):
        """Add benchmark result"""
        ops_per_sec = operations / duration if duration > 0 else 0
        self.results[test_name] = {
            "duration": duration,
            "operations": operations,
            "ops_per_sec": ops_per_sec,
        }

    def report(self) -> str:
        """Generate benchmark report"""
        lines = ["\n=== Rate Limiter Performance Benchmark Results ===\n"]
        for test_name, result in self.results.items():
            lines.append(
                f"{test_name}:\n"
                f"  Duration: {result['duration']:.4f}s\n"
                f"  Operations: {result['operations']}\n"
                f"  Ops/sec: {result['ops_per_sec']:.2f}\n"
            )
        return "\n".join(lines)


@pytest.fixture
def benchmark_results():
    """Benchmark results collector"""
    return BenchmarkResults()


@pytest.mark.asyncio
async def test_token_bucket_consume_performance(benchmark_results):
    """Benchmark token bucket consume operation"""
    bucket = TokenBucket(rate=1000.0, capacity=2000.0)
    num_operations = 10000

    start = time.perf_counter()
    for _ in range(num_operations):
        await bucket.consume(1.0)
    duration = time.perf_counter() - start

    benchmark_results.add("token_bucket_consume", duration, num_operations)

    # Assert performance target: > 50,000 ops/sec
    ops_per_sec = num_operations / duration
    assert ops_per_sec > 50000, f"Token bucket too slow: {ops_per_sec:.2f} ops/sec"


@pytest.mark.asyncio
async def test_rate_limiter_check_performance(benchmark_results):
    """Benchmark rate limiter check operation"""
    rate_limiter = RateLimiter()
    num_operations = 10000

    start = time.perf_counter()
    for i in range(num_operations):
        try:
            await rate_limiter.check_ip_rate_limit(f"192.168.1.{i % 255}", rate=1000.0, capacity=2000.0)
        except Exception:
            pass
    duration = time.perf_counter() - start

    benchmark_results.add("rate_limiter_check", duration, num_operations)

    # Assert performance target: > 20,000 ops/sec
    ops_per_sec = num_operations / duration
    assert ops_per_sec > 20000, f"Rate limiter too slow: {ops_per_sec:.2f} ops/sec"


@pytest.mark.asyncio
async def test_rate_limiter_parallel_checks(benchmark_results):
    """Benchmark parallel rate limiter checks"""
    rate_limiter = RateLimiter()
    num_operations = 10000
    concurrency = 100

    async def check_batch():
        for i in range(num_operations // concurrency):
            try:
                await rate_limiter.check_ip_rate_limit(f"192.168.1.{i % 255}", rate=1000.0, capacity=2000.0)
            except Exception:
                pass

    start = time.perf_counter()
    tasks = [check_batch() for _ in range(concurrency)]
    await asyncio.gather(*tasks)
    duration = time.perf_counter() - start

    benchmark_results.add("rate_limiter_parallel", duration, num_operations)

    # Assert performance target: > 50,000 ops/sec (with parallelism)
    ops_per_sec = num_operations / duration
    assert ops_per_sec > 50000, f"Parallel rate limiting too slow: {ops_per_sec:.2f} ops/sec"


@pytest.mark.asyncio
async def test_rate_limiter_multi_type_performance(benchmark_results):
    """Benchmark rate limiter with multiple limiter types"""
    rate_limiter = RateLimiter()
    num_operations = 5000

    start = time.perf_counter()
    for i in range(num_operations):
        ip = f"192.168.1.{i % 255}"
        user = f"user-{i % 1000}"
        endpoint = f"/endpoint-{i % 10}"

        try:
            await rate_limiter.check_ip_rate_limit(ip, rate=1000.0, capacity=2000.0)
            await rate_limiter.check_user_rate_limit(user, rate=100.0, capacity=200.0)
            await rate_limiter.check_endpoint_rate_limit(endpoint, rate=5000.0, capacity=10000.0)
        except Exception:
            pass
    duration = time.perf_counter() - start

    # Total operations is 3x (ip + user + endpoint checks)
    total_ops = num_operations * 3
    benchmark_results.add("rate_limiter_multi_type", duration, total_ops)

    # Assert performance target: > 15,000 ops/sec
    ops_per_sec = total_ops / duration
    assert ops_per_sec > 15000, f"Multi-type rate limiting too slow: {ops_per_sec:.2f} ops/sec"


@pytest.mark.asyncio
async def test_rate_limiter_cleanup_performance(benchmark_results):
    """Benchmark rate limiter cleanup operation"""
    rate_limiter = RateLimiter()

    # Create many buckets
    for i in range(1000):
        await rate_limiter.check_ip_rate_limit(f"192.168.1.{i}", rate=100.0, capacity=200.0)

    num_cleanups = 100

    start = time.perf_counter()
    for _ in range(num_cleanups):
        await rate_limiter.cleanup_idle_buckets()
    duration = time.perf_counter() - start

    benchmark_results.add("rate_limiter_cleanup", duration, num_cleanups)

    # Assert performance target: > 10 cleanups/sec
    cleanups_per_sec = num_cleanups / duration
    assert cleanups_per_sec > 10, f"Cleanup too slow: {cleanups_per_sec:.2f} cleanups/sec"


@pytest.mark.asyncio
async def test_report_results(benchmark_results):
    """Print benchmark results"""
    print(benchmark_results.report())
