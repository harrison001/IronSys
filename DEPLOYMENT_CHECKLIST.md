# IronSys Production Deployment Checklist

## Pre-Deployment Checklist

### 1. Infrastructure Prerequisites

#### PostgreSQL Database
- [ ] PostgreSQL 15+ instance provisioned
- [ ] Database `ironsys` created
- [ ] User credentials configured with appropriate permissions
- [ ] Connection pooling configured (PgBouncer/RDS Proxy)
- [ ] Backup schedule configured
- [ ] Point-in-time recovery enabled
- [ ] SSL/TLS encryption enabled
- [ ] Network access configured (security groups/firewall)
- [ ] Performance Insights / monitoring enabled

#### Redis Cache
- [ ] Redis 7+ instance provisioned
- [ ] Cluster mode configured (if using Redis Cluster)
- [ ] Persistence configured (AOF + RDB)
- [ ] Memory limits set appropriately
- [ ] Eviction policy configured (allkeys-lru recommended)
- [ ] SSL/TLS encryption enabled
- [ ] Network access configured
- [ ] Backup schedule configured

#### Kafka Message Broker
- [ ] Kafka cluster provisioned (3+ brokers for production)
- [ ] Topics created:
  - [ ] `reservations` (partitions: 10+, replication: 3)
  - [ ] `slots` (partitions: 10+, replication: 3)
- [ ] Retention policies configured
- [ ] Consumer groups configured
- [ ] SSL/TLS encryption enabled
- [ ] Authentication configured (SASL)
- [ ] Monitoring enabled (Kafka Exporter)

#### Kubernetes Cluster
- [ ] Kubernetes 1.24+ cluster provisioned
- [ ] Cluster autoscaler configured
- [ ] Node pools configured:
  - [ ] API pool (3+ nodes, multi-AZ)
  - [ ] Worker pool (2+ nodes, multi-AZ)
- [ ] Ingress controller installed (nginx/traefik)
- [ ] Cert-manager installed for TLS
- [ ] Metrics server installed
- [ ] Prometheus operator installed
- [ ] Grafana installed
- [ ] OpenTelemetry collector installed

### 2. Configuration

#### Secrets Management
- [ ] Database credentials stored in Kubernetes secrets
- [ ] Redis credentials stored in Kubernetes secrets
- [ ] Kafka credentials stored in Kubernetes secrets
- [ ] TLS certificates stored in Kubernetes secrets
- [ ] Consider using external secret management (Vault, AWS Secrets Manager)

#### Environment Configuration
- [ ] Review `k8s/overlays/prod/configmap-patch.yaml`
- [ ] Update `DATABASE_URL` with production endpoint
- [ ] Update `REDIS_URL` with production endpoint
- [ ] Update `KAFKA_BROKERS` with production endpoints
- [ ] Update `OTLP_ENDPOINT` with OpenTelemetry collector endpoint
- [ ] Verify resource limits in `k8s/overlays/prod/deployment-patch.yaml`
- [ ] Verify replica counts (API: 5, Worker: 4)

#### DNS and Ingress
- [ ] DNS A/CNAME records configured
- [ ] TLS certificates provisioned
- [ ] Ingress resource configured with production domain
- [ ] SSL/TLS termination configured
- [ ] HTTP to HTTPS redirect enabled

### 3. Database Migrations

- [ ] Backup current database (if applicable)
- [ ] Run database schema migrations:
  ```bash
  kubectl exec -it -n ironsys deployment/python-api -- python -m alembic upgrade head
  ```
- [ ] Verify migrations completed successfully
- [ ] Check event_log table exists with correct schema
- [ ] Create initial test data (if needed)

### 4. Container Images

- [ ] Build production images:
  ```bash
  docker build -t ironsys/python-api:v1.3.0 -f python/Dockerfile .
  docker build -t ironsys/python-worker:v1.3.0 -f python/Dockerfile.worker .
  ```
- [ ] Push images to container registry:
  ```bash
  docker push ironsys/python-api:v1.3.0
  docker push ironsys/python-worker:v1.3.0
  ```
- [ ] Scan images for vulnerabilities (Trivy, Clair)
- [ ] Update image tags in `k8s/overlays/prod/kustomization.yaml`

### 5. Monitoring and Observability

#### Prometheus
- [ ] Deploy Prometheus ServiceMonitor:
  ```bash
  kubectl apply -f infra/prometheus/servicemonitor.yaml
  ```
- [ ] Deploy alert rules:
  ```bash
  kubectl apply -f infra/prometheus/alerts/ironsys-alerts.yaml
  ```
- [ ] Verify Prometheus is scraping metrics
- [ ] Configure AlertManager notification channels (Slack, PagerDuty)

#### Grafana
- [ ] Import IronSys dashboard:
  ```bash
  kubectl apply -f infra/grafana/dashboards/ironsys-overview.json
  ```
- [ ] Configure data sources (Prometheus, Loki)
- [ ] Set up dashboard folders
- [ ] Configure user access

#### OpenTelemetry
- [ ] Verify OTLP collector is running
- [ ] Configure trace sampling (recommend 10% for production)
- [ ] Configure trace retention
- [ ] Set up trace visualization (Jaeger/Tempo)

### 6. Security

#### Network Policies
- [ ] Apply network policies:
  ```bash
  kubectl apply -f k8s/overlays/prod/network-policy.yaml
  ```
- [ ] Verify egress/ingress rules
- [ ] Test connectivity between services

#### Pod Security
- [ ] Enable Pod Security Standards (restricted)
- [ ] Run containers as non-root user
- [ ] Drop unnecessary capabilities
- [ ] Enable read-only root filesystem where possible
- [ ] Configure seccomp profiles

#### RBAC
- [ ] Create service accounts for workloads
- [ ] Configure minimal RBAC permissions
- [ ] Avoid using default service account

## Deployment Steps

### 1. Deploy to Staging First

- [ ] Deploy to staging environment:
  ```bash
  kubectl apply -k k8s/overlays/staging
  ```
- [ ] Run smoke tests
- [ ] Run integration tests
- [ ] Run load tests
- [ ] Monitor for 24+ hours

### 2. Production Deployment

#### Pre-deployment
- [ ] Announce maintenance window (if needed)
- [ ] Create database backup
- [ ] Create configuration backup:
  ```bash
  kubectl get all,configmap,secret -n ironsys -o yaml > backup-$(date +%Y%m%d).yaml
  ```

#### Deploy

1. **Apply namespace and configurations**:
   ```bash
   kubectl apply -f k8s/base/namespace.yaml
   kubectl apply -k k8s/overlays/prod
   ```

2. **Verify deployment**:
   ```bash
   kubectl get pods -n ironsys -w
   ```

3. **Wait for pods to be ready**:
   ```bash
   kubectl wait --for=condition=ready pod -l app=ironsys -n ironsys --timeout=300s
   ```

4. **Check pod status**:
   ```bash
   kubectl get pods -n ironsys
   kubectl describe pods -n ironsys
   ```

5. **Check logs for errors**:
   ```bash
   kubectl logs -n ironsys -l component=api --tail=100
   kubectl logs -n ironsys -l component=worker --tail=100
   ```

### 3. Post-Deployment Verification

#### Health Checks
- [ ] Verify health endpoint:
  ```bash
  curl https://api.ironsys.example.com/health
  ```
- [ ] Check all services are healthy
- [ ] Verify database connectivity
- [ ] Verify Redis connectivity
- [ ] Verify Kafka connectivity

#### Functional Tests
- [ ] Test reservation creation:
  ```bash
  curl -X POST https://api.ironsys.example.com/reserve \
    -H "Content-Type: application/json" \
    -H "Idempotency-Key: test-123" \
    -d '{"user_id": "test-user", "slot_id": "test-slot"}'
  ```
- [ ] Test slot retrieval:
  ```bash
  curl https://api.ironsys.example.com/slots/{slot_id}
  ```
- [ ] Verify idempotency
- [ ] Test rate limiting
- [ ] Test circuit breaker recovery

#### Monitoring Verification
- [ ] Check Prometheus targets are up
- [ ] Check metrics are being collected
- [ ] Check Grafana dashboards showing data
- [ ] Check OpenTelemetry traces are being collected
- [ ] Verify alert rules are loaded

#### Performance Verification
- [ ] Check API latency (P95 < 500ms)
- [ ] Check throughput meets baseline
- [ ] Check cache hit rate (> 70%)
- [ ] Check database query performance
- [ ] Check Kafka consumer lag (< 1000)

### 4. Scaling Verification

#### Auto-scaling
- [ ] Verify HPA is configured:
  ```bash
  kubectl get hpa -n ironsys
  ```
- [ ] Test scale-up behavior (load test)
- [ ] Test scale-down behavior
- [ ] Verify pod disruption budgets

#### Manual Scaling (if needed)
```bash
kubectl scale deployment python-api -n ironsys --replicas=10
kubectl scale deployment python-worker -n ironsys --replicas=8
```

## Post-Deployment

### 1. Monitoring

- [ ] Monitor error rates (target: < 0.1%)
- [ ] Monitor latency (P95 < 500ms, P99 < 1s)
- [ ] Monitor cache hit rate (target: > 70%)
- [ ] Monitor consumer lag (target: < 1000)
- [ ] Monitor resource utilization (CPU < 70%, Memory < 80%)
- [ ] Monitor circuit breaker states
- [ ] Monitor outbox pending events

### 2. Alerting

- [ ] Verify critical alerts are configured
- [ ] Test alert notification delivery
- [ ] Document on-call runbooks
- [ ] Set up escalation policies

### 3. Documentation

- [ ] Update deployment documentation
- [ ] Document production configuration
- [ ] Document rollback procedures
- [ ] Update runbooks

## Rollback Procedure

### Quick Rollback

1. **Rollback deployment**:
   ```bash
   kubectl rollout undo deployment/python-api -n ironsys
   kubectl rollout undo deployment/python-worker -n ironsys
   ```

2. **Verify rollback**:
   ```bash
   kubectl rollout status deployment/python-api -n ironsys
   kubectl rollout status deployment/python-worker -n ironsys
   ```

### Database Rollback

1. **Restore from backup** (if schema changed):
   ```bash
   kubectl exec -i -n ironsys <postgres-pod> -- psql -U admin ironsys < backup.sql
   ```

2. **Run migration rollback** (if using migrations):
   ```bash
   kubectl exec -it -n ironsys deployment/python-api -- python -m alembic downgrade -1
   ```

## Troubleshooting

### Pods Not Starting

```bash
kubectl describe pod <pod-name> -n ironsys
kubectl logs <pod-name> -n ironsys --previous
```

### Database Connection Issues

```bash
kubectl exec -it -n ironsys <pod-name> -- nc -zv <db-host> 5432
kubectl logs <pod-name> -n ironsys | grep -i "database\|postgres"
```

### Redis Connection Issues

```bash
kubectl exec -it -n ironsys <pod-name> -- nc -zv <redis-host> 6379
kubectl logs <pod-name> -n ironsys | grep -i "redis\|cache"
```

### Kafka Connection Issues

```bash
kubectl exec -it -n ironsys <pod-name> -- nc -zv <kafka-host> 9092
kubectl logs <pod-name> -n ironsys | grep -i "kafka"
```

### High Memory Usage

```bash
kubectl top pods -n ironsys
kubectl describe pod <pod-name> -n ironsys | grep -A 5 "Limits\|Requests"
```

### Circuit Breaker Open

```bash
# Check circuit breaker metrics
curl https://api.ironsys.example.com/metrics | grep circuit_breaker_state

# Check underlying service health
kubectl logs <pod-name> -n ironsys | grep -i "circuit\|failure"
```

## Performance Testing

### Load Testing

Use k6 or similar tool:

```javascript
// load-test.js
import http from 'k6/http';
import { check, sleep } from 'k6';

export let options = {
  stages: [
    { duration: '2m', target: 100 },  // Ramp up
    { duration: '5m', target: 100 },  // Stay at 100
    { duration: '2m', target: 200 },  // Ramp to 200
    { duration: '5m', target: 200 },  // Stay at 200
    { duration: '2m', target: 0 },    // Ramp down
  ],
  thresholds: {
    http_req_duration: ['p(95)<500'],  // 95% < 500ms
    http_req_failed: ['rate<0.01'],    // Error rate < 1%
  },
};

export default function () {
  const url = 'https://api.ironsys.example.com/reserve';
  const payload = JSON.stringify({
    user_id: `user-${__VU}`,
    slot_id: `slot-${Math.floor(Math.random() * 100)}`,
  });
  const params = {
    headers: {
      'Content-Type': 'application/json',
      'Idempotency-Key': `${__VU}-${__ITER}`,
    },
  };

  const res = http.post(url, payload, params);
  check(res, {
    'status is 202': (r) => r.status === 202,
    'response time < 500ms': (r) => r.timings.duration < 500,
  });

  sleep(1);
}
```

Run test:
```bash
k6 run load-test.js
```

## SLO/SLI Definitions

### Service Level Objectives

- **Availability**: 99.9% uptime (< 43.2 minutes downtime/month)
- **Latency**: P95 < 500ms, P99 < 1s
- **Error Rate**: < 0.1% of requests
- **Throughput**: Handle 10,000+ req/s peak

### Service Level Indicators

- **Availability**: `(successful_requests / total_requests) > 0.999`
- **Latency**: `histogram_quantile(0.95, request_duration) < 0.5s`
- **Error Rate**: `(error_requests / total_requests) < 0.001`
- **Throughput**: `rate(requests_total[1m]) > 10000`

## Maintenance Tasks

### Daily
- [ ] Check dashboard for anomalies
- [ ] Review error logs
- [ ] Check alert notifications
- [ ] Monitor resource usage trends

### Weekly
- [ ] Review performance metrics
- [ ] Check for security updates
- [ ] Review capacity planning
- [ ] Clean up old logs

### Monthly
- [ ] Review and update runbooks
- [ ] Conduct disaster recovery drill
- [ ] Review and optimize resource allocations
- [ ] Update dependencies
- [ ] Security audit

## Emergency Contacts

- **On-Call Engineer**: [Contact Info]
- **Database Admin**: [Contact Info]
- **Infrastructure Team**: [Contact Info]
- **Security Team**: [Contact Info]

## References

- [Kubernetes Deployment Guide](k8s/README.md)
- [API Documentation](README.md)
- [Architecture Documentation](ARCHITECTURE.md)
- [Runbook](RUNBOOK.md)
