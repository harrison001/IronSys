"""
IronSys Load Testing with Locust
Tests both read and write paths with realistic traffic patterns
"""
import random
import uuid
from locust import HttpUser, task, between, events
from locust.contrib.fasthttp import FastHttpUser


# Predefined slot IDs (from seed data)
SLOT_IDS = [
    "11111111-1111-1111-1111-111111111111",
    "22222222-2222-2222-2222-222222222222",
    "33333333-3333-3333-3333-333333333333",
]


class ReservationUser(FastHttpUser):
    """
    Simulates user behavior for reservation system
    - 80% reads (GET /slots)
    - 20% writes (POST /reserve)
    """

    wait_time = between(0.1, 0.5)  # 0.1-0.5 seconds between requests
    host = "http://localhost:8001"

    def on_start(self):
        """Called when a user starts"""
        self.user_id = str(uuid.uuid4())

    @task(8)  # 80% of requests
    def get_slot(self):
        """Read path: Get slot information"""
        slot_id = random.choice(SLOT_IDS)
        with self.client.get(
            f"/slots/{slot_id}",
            catch_response=True,
            name="/slots/[id]",
        ) as response:
            if response.status_code == 200:
                data = response.json()
                # Verify response structure
                if "id" in data and "capacity" in data and "available" in data:
                    response.success()
                else:
                    response.failure("Invalid response structure")
            else:
                response.failure(f"Got status code {response.status_code}")

    @task(2)  # 20% of requests
    def reserve_slot(self):
        """Write path: Make a reservation"""
        slot_id = random.choice(SLOT_IDS)
        user_id = str(uuid.uuid4())  # Random user for each reservation

        payload = {
            "slot_id": slot_id,
            "user_id": user_id,
        }

        with self.client.post(
            "/reserve",
            json=payload,
            catch_response=True,
            name="/reserve",
        ) as response:
            if response.status_code == 202:
                data = response.json()
                if "id" in data and data["status"] == "pending":
                    response.success()
                else:
                    response.failure("Invalid response structure")
            elif response.status_code == 409:
                # Capacity full or duplicate - expected
                response.success()
            elif response.status_code == 500:
                response.failure("Server error")
            else:
                response.failure(f"Got status code {response.status_code}")


class ReadHeavyUser(FastHttpUser):
    """
    Read-heavy user (cache performance test)
    - 95% reads
    - 5% writes
    """

    wait_time = between(0.05, 0.2)
    host = "http://localhost:8001"

    @task(19)
    def get_slot(self):
        """Read from cache"""
        slot_id = random.choice(SLOT_IDS)
        self.client.get(f"/slots/{slot_id}", name="/slots/[id]")

    @task(1)
    def reserve_slot(self):
        """Occasional write"""
        slot_id = random.choice(SLOT_IDS)
        user_id = str(uuid.uuid4())
        self.client.post(
            "/reserve",
            json={"slot_id": slot_id, "user_id": user_id},
            name="/reserve",
        )


class WriteHeavyUser(FastHttpUser):
    """
    Write-heavy user (Kafka throughput test)
    - 30% reads
    - 70% writes
    """

    wait_time = between(0.1, 0.3)
    host = "http://localhost:8001"

    @task(3)
    def get_slot(self):
        """Check slot status"""
        slot_id = random.choice(SLOT_IDS)
        self.client.get(f"/slots/{slot_id}", name="/slots/[id]")

    @task(7)
    def reserve_slot(self):
        """Heavy write load"""
        slot_id = random.choice(SLOT_IDS)
        user_id = str(uuid.uuid4())
        self.client.post(
            "/reserve",
            json={"slot_id": slot_id, "user_id": user_id},
            name="/reserve",
        )


class HealthCheckUser(FastHttpUser):
    """Monitor health endpoint"""

    wait_time = between(5, 10)
    host = "http://localhost:8001"

    @task
    def health_check(self):
        """Check system health"""
        self.client.get("/health", name="/health")


@events.test_start.add_listener
def on_test_start(environment, **kwargs):
    """Called when test starts"""
    print("=" * 60)
    print("IronSys Load Test Starting")
    print("=" * 60)
    print(f"Target: {environment.host}")
    print(f"Users: {environment.runner.target_user_count}")
    print("=" * 60)


@events.test_stop.add_listener
def on_test_stop(environment, **kwargs):
    """Called when test stops"""
    print("=" * 60)
    print("IronSys Load Test Completed")
    print("=" * 60)
    stats = environment.stats
    print(f"Total requests: {stats.total.num_requests}")
    print(f"Total failures: {stats.total.num_failures}")
    print(f"Average response time: {stats.total.avg_response_time:.2f}ms")
    print(f"Median response time: {stats.total.median_response_time:.2f}ms")
    print(f"95th percentile: {stats.total.get_response_time_percentile(0.95):.2f}ms")
    print(f"99th percentile: {stats.total.get_response_time_percentile(0.99):.2f}ms")
    print(f"RPS: {stats.total.total_rps:.2f}")
    print("=" * 60)
