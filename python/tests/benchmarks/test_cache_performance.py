"""
Cache Performance Benchmarks
Tests cache operations performance and SWR effectiveness
"""
import asyncio
import json
import time
from typing import Dict, Any
import pytest
from unittest.mock import AsyncMock, MagicMock

from app.services.cache import CacheService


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
        lines = ["\n=== Cache Performance Benchmark Results ===\n"]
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


@pytest.fixture
def mock_cache():
    """Mock cache service with realistic latency"""
    cache = CacheService()
    cache.client = AsyncMock()

    # Simulate realistic Redis latency (1-2ms)
    async def mock_get(key):
        await asyncio.sleep(0.001)  # 1ms latency
        return json.dumps({"id": "123", "name": "Test Slot", "capacity": 100})

    async def mock_set(key, value, *args, **kwargs):
        await asyncio.sleep(0.001)  # 1ms latency
        return True

    async def mock_pipeline():
        pipe = AsyncMock()
        pipe.get = AsyncMock(side_effect=lambda k: pipe)
        pipe.execute = AsyncMock(return_value=[
            json.dumps({"id": "123", "name": "Test Slot"}),
            None
        ])
        await asyncio.sleep(0.001)  # 1ms latency for pipeline
        return pipe

    cache.client.get = AsyncMock(side_effect=mock_get)
    cache.client.set = AsyncMock(side_effect=mock_set)
    cache.client.pipeline = mock_pipeline
    cache.client.ping = AsyncMock(return_value=True)

    return cache


@pytest.mark.asyncio
async def test_cache_get_performance(mock_cache, benchmark_results):
    """Benchmark cache get operations"""
    num_operations = 1000

    start = time.perf_counter()
    for i in range(num_operations):
        await mock_cache.get(f"slot:{i}")
    duration = time.perf_counter() - start

    benchmark_results.add("cache_get", duration, num_operations)

    # Assert performance target: > 500 ops/sec
    ops_per_sec = num_operations / duration
    assert ops_per_sec > 500, f"Cache get too slow: {ops_per_sec:.2f} ops/sec"


@pytest.mark.asyncio
async def test_cache_set_performance(mock_cache, benchmark_results):
    """Benchmark cache set operations"""
    num_operations = 1000
    test_data = {"id": "123", "name": "Test Slot", "capacity": 100}

    start = time.perf_counter()
    for i in range(num_operations):
        await mock_cache.set(f"slot:{i}", test_data)
    duration = time.perf_counter() - start

    benchmark_results.add("cache_set", duration, num_operations)

    # Assert performance target: > 500 ops/sec
    ops_per_sec = num_operations / duration
    assert ops_per_sec > 500, f"Cache set too slow: {ops_per_sec:.2f} ops/sec"


@pytest.mark.asyncio
async def test_cache_swr_performance(mock_cache, benchmark_results):
    """Benchmark SWR cache performance"""
    num_operations = 1000

    start = time.perf_counter()
    for i in range(num_operations):
        await mock_cache.get_with_swr(f"slot:{i}")
    duration = time.perf_counter() - start

    benchmark_results.add("cache_swr", duration, num_operations)

    # Assert performance target: > 400 ops/sec (slightly slower due to pipeline)
    ops_per_sec = num_operations / duration
    assert ops_per_sec > 400, f"Cache SWR too slow: {ops_per_sec:.2f} ops/sec"


@pytest.mark.asyncio
async def test_cache_parallel_reads(mock_cache, benchmark_results):
    """Benchmark parallel cache reads"""
    num_operations = 1000
    concurrency = 50

    async def read_batch():
        tasks = []
        for i in range(num_operations // concurrency):
            tasks.append(mock_cache.get(f"slot:{i}"))
        await asyncio.gather(*tasks)

    start = time.perf_counter()
    tasks = [read_batch() for _ in range(concurrency)]
    await asyncio.gather(*tasks)
    duration = time.perf_counter() - start

    benchmark_results.add("cache_parallel_reads", duration, num_operations)

    # Assert performance target: > 2000 ops/sec (with parallelism)
    ops_per_sec = num_operations / duration
    assert ops_per_sec > 2000, f"Parallel reads too slow: {ops_per_sec:.2f} ops/sec"


@pytest.mark.asyncio
async def test_cache_mixed_workload(mock_cache, benchmark_results):
    """Benchmark mixed read/write workload (80/20)"""
    num_operations = 1000
    test_data = {"id": "123", "name": "Test Slot"}

    start = time.perf_counter()
    for i in range(num_operations):
        if i % 5 == 0:  # 20% writes
            await mock_cache.set(f"slot:{i}", test_data)
        else:  # 80% reads
            await mock_cache.get(f"slot:{i}")
    duration = time.perf_counter() - start

    benchmark_results.add("cache_mixed_workload", duration, num_operations)

    # Assert performance target: > 500 ops/sec
    ops_per_sec = num_operations / duration
    assert ops_per_sec > 500, f"Mixed workload too slow: {ops_per_sec:.2f} ops/sec"


@pytest.mark.asyncio
async def test_report_results(benchmark_results):
    """Print benchmark results"""
    print(benchmark_results.report())
