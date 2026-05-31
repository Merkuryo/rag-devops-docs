# Deployment Guide

## Overview

This guide covers all deployment strategies, procedures, and policies for releasing software to
production. It is the authoritative reference for engineers and release managers. All deployments
to the `staging` and `production` environments must follow this guide. The guide assumes a
Kubernetes-based platform with Helm for packaging and ArgoCD or a CI/CD pipeline (GitHub Actions)
for delivery.

---

## Deployment Types

### Rolling Deployment (Default)

The default strategy. Kubernetes replaces pods gradually, ensuring zero downtime. New pods are
created before old ones are terminated. Traffic continues to flow throughout the rollout.

**When to use:** All standard feature releases and bug fixes where backward compatibility is
maintained (API contracts unchanged, database migrations are additive only).

**Kubernetes rolling update config:**

```yaml
spec:
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1          # At most 1 extra pod above desired count
      maxUnavailable: 0    # Never reduce below desired count during rollout
```

**Deploy:**

```bash
# Update the image tag in Helm values and run:
helm upgrade myapp ./charts/myapp \
  --set image.tag=v2.3.1 \
  --namespace production \
  --atomic \
  --timeout 5m

# Or directly via kubectl:
kubectl set image deployment/myapp app=myregistry.io/myapp:v2.3.1 -n production
kubectl rollout status deployment/myapp -n production --timeout=5m
```

---

### Blue-Green Deployment

Two identical production environments (blue = current live, green = new version). Traffic is
switched atomically via a Service or Ingress selector update after green is fully healthy.

**When to use:**
- Breaking API or schema changes requiring instant cutover
- High-risk releases where instant rollback is required
- Database migrations that are not easily reversible

**Procedure:**

```bash
# 1. Deploy the new version as the "green" deployment (not yet receiving traffic)
helm upgrade myapp-green ./charts/myapp \
  --set image.tag=v3.0.0 \
  --set service.selector.slot=green \
  --namespace production

# 2. Validate green is healthy
kubectl rollout status deployment/myapp-green -n production
kubectl exec -it deploy/myapp-green -n production -- curl -sf http://localhost:8080/healthz

# 3. Run smoke tests against green (via port-forward or internal service)
kubectl port-forward svc/myapp-green 8080:80 -n production &
./scripts/smoke-tests.sh http://localhost:8080

# 4. Switch production traffic to green
kubectl patch service myapp -n production \
  -p '{"spec":{"selector":{"slot":"green"}}}'

# 5. Validate production traffic is flowing correctly (check dashboards)
# 6. Decommission blue after confidence period (30 min minimum)
kubectl delete deployment myapp-blue -n production
```

---

### Canary Deployment

A small percentage of traffic is routed to the new version while the majority continues on the
stable version. Gradually increase traffic weight as confidence grows.

**When to use:**
- Releases with uncertain performance characteristics
- A/B testing new features
- Gradual rollout to detect regressions before full release

**Procedure using Argo Rollouts or Nginx Ingress weight annotations:**

```yaml
# Ingress with canary annotation (nginx-ingress-controller)
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: myapp-canary
  namespace: production
  annotations:
    nginx.ingress.kubernetes.io/canary: "true"
    nginx.ingress.kubernetes.io/canary-weight: "10"   # 10% of traffic
spec:
  rules:
  - host: api.company.com
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: myapp-canary
            port:
              number: 80
```

```bash
# Deploy canary at 10%
kubectl apply -f canary-ingress.yaml

# Monitor error rate on canary vs stable
# After 30 min with no issues, increase to 50%
kubectl annotate ingress myapp-canary -n production \
  nginx.ingress.kubernetes.io/canary-weight=50 --overwrite

# Full promotion — remove canary ingress and update stable deployment
kubectl delete ingress myapp-canary -n production
kubectl set image deployment/myapp app=myregistry.io/myapp:v2.3.1 -n production
```

---

## Pre-Deployment Checklist

Complete all items before triggering any production deployment:

- [ ] PR merged and CI/CD pipeline green (all tests, lint, security scans passed)
- [ ] Peer review approved by at least 1 engineer (2 for P0-risk changes)
- [ ] Change ticket created and linked to deploy (Jira: RELEASE-XXXX)
- [ ] Database migrations reviewed and tested on staging
- [ ] Rollback procedure documented and rehearsed if schema-breaking
- [ ] Feature flags configured if feature is not yet fully ready
- [ ] Dependent service versions confirmed compatible
- [ ] Staging deploy successful with no errors for >30 minutes
- [ ] On-call engineer notified of planned production deployment
- [ ] Deployment window confirmed (avoid deployments during peak traffic hours)
- [ ] Runbook for this release reviewed (if new service or major change)

---

## CI/CD Pipeline Overview

The pipeline runs on GitHub Actions. Every push to `main` triggers:

1. **Build** — Docker image built and tagged with git SHA
2. **Unit tests** — `pytest` / `go test` / `npm test` depending on language
3. **Integration tests** — Docker Compose environment with real database
4. **Security scan** — Trivy image scan, Semgrep SAST
5. **Push image** — Tagged image pushed to ECR
6. **Deploy to staging** — Helm upgrade to `staging` namespace (auto)
7. **Smoke tests** — Automated smoke test suite against staging
8. **Deploy to production** — Manual approval gate in GitHub Actions (required)
9. **Post-deploy validation** — Automated check that error rate is below 0.1%

```yaml
# .github/workflows/deploy.yml (excerpt)
jobs:
  deploy-production:
    needs: [build, test, staging-deploy, smoke-tests]
    environment: production   # requires manual approval
    steps:
      - name: Deploy to production
        run: |
          helm upgrade myapp ./charts/myapp \
            --set image.tag=${{ github.sha }} \
            --namespace production \
            --atomic \
            --timeout 5m
```

---

## Helm Chart Deployments

All services are packaged as Helm charts under `./charts/`. The standard chart structure:

```
charts/myapp/
├── Chart.yaml
├── values.yaml              # Default values (non-sensitive)
├── values-staging.yaml      # Staging overrides
├── values-production.yaml   # Production overrides
└── templates/
    ├── deployment.yaml
    ├── service.yaml
    ├── ingress.yaml
    ├── hpa.yaml
    ├── configmap.yaml
    └── serviceaccount.yaml
```

```bash
# Lint the chart before deploying
helm lint ./charts/myapp

# Dry-run to preview changes
helm upgrade myapp ./charts/myapp \
  -f charts/myapp/values-production.yaml \
  --set image.tag=v2.3.1 \
  --namespace production \
  --dry-run

# Deploy
helm upgrade --install myapp ./charts/myapp \
  -f charts/myapp/values-production.yaml \
  --set image.tag=v2.3.1 \
  --namespace production \
  --atomic \
  --timeout 5m

# View deployed release history
helm history myapp -n production

# Rollback Helm release
helm rollback myapp 3 -n production
```

---

## Environment Configurations

| Environment | Namespace | Replicas | Resources | Auto-deploy |
|---|---|---|---|---|
| Development | `dev` | 1 | 100m CPU / 128Mi | On every PR |
| Staging | `staging` | 2 | 250m CPU / 256Mi | On merge to main |
| Production | `production` | 3–10 (HPA) | 500m CPU / 512Mi | Manual approval |

**Environment-specific values (values-production.yaml):**

```yaml
replicaCount: 3

image:
  repository: 123456789.dkr.ecr.us-east-1.amazonaws.com/myapp
  pullPolicy: IfNotPresent

resources:
  requests:
    cpu: 500m
    memory: 512Mi
  limits:
    cpu: "2"
    memory: 1Gi

autoscaling:
  enabled: true
  minReplicas: 3
  maxReplicas: 10
  targetCPUUtilizationPercentage: 70

ingress:
  enabled: true
  host: api.company.com
  tls: true
  certIssuer: letsencrypt-production
```

---

## Database Migration Procedures

All migrations use Alembic (Python) or Flyway (Java). Migrations run as a Kubernetes Job
before the main deployment.

```bash
# Run migrations as a pre-deploy Job
kubectl apply -f k8s/jobs/db-migrate.yaml -n production

# Monitor Job completion
kubectl wait --for=condition=complete job/db-migrate -n production --timeout=120s

# Check Job logs if it fails
kubectl logs job/db-migrate -n production
```

**Migration rules:**
- Migrations must always be **backward compatible** with the current running version
- Never drop columns or tables in the same release as the code that removes usage
- Add column → deploy code that uses column → (next release) make column NOT NULL
- Large table migrations (>1M rows) must use online schema change tools (pt-online-schema-change or gh-ost)

---

## Feature Flags

Feature flags are managed via Unleash (self-hosted) at `https://flags.internal.company.com`.

```python
# Python usage
from unleash_client import UnleashClient

client = UnleashClient(url="https://flags.internal.company.com/api", app_name="myapp")
client.initialize_client()

if client.is_enabled("new-checkout-flow", {"userId": user.id}):
    return new_checkout_flow(cart)
else:
    return legacy_checkout_flow(cart)
```

**Deployment with feature flags:**
1. Merge code with flag disabled (safe to deploy without activating feature)
2. Deploy to production
3. Enable flag for 5% of users in Unleash → monitor metrics for 30 min
4. Gradually increase to 25%, 50%, 100%
5. After 100% and stable for 1 week: remove flag and clean up code

---

## Rollback Procedures

### Helm Rollback (Recommended)

```bash
# Check release history
helm history myapp -n production

# Rollback to previous release
helm rollback myapp -n production

# Rollback to specific revision
helm rollback myapp 5 -n production

# Monitor rollback
kubectl rollout status deployment/myapp -n production
```

### kubectl Rollback

```bash
kubectl rollout undo deployment/myapp -n production
kubectl rollout status deployment/myapp -n production
```

### Emergency Image Pin

```bash
kubectl set image deployment/myapp app=myregistry.io/myapp:v2.2.9 -n production
```

---

## Smoke Tests

Automated smoke tests run after every staging and production deployment:

```bash
# Run smoke test suite
./scripts/smoke-tests.sh https://api.company.com

# Expected: all tests exit 0 within 60 seconds
# Tests include:
#   - GET /health → 200 OK
#   - GET /api/v1/products → 200, non-empty array
#   - POST /api/v1/cart (test user) → 201 Created
#   - GET /api/v1/cart/{id} → 200, correct data
```

CI/CD pipeline fails and alerts on-call if smoke tests fail after production deploy.

---

## Deployment Monitoring

After every production deployment, monitor these dashboards for at least 15 minutes:

- **Error rate** (Grafana: Production Overview → HTTP 5xx Rate) — should remain <0.1%
- **Latency p99** (Grafana: Service Latency → p99) — should not increase >20% from baseline
- **Pod restarts** (Grafana: Kubernetes / Pod Health) — should be 0 new restarts
- **Database connections** — should not spike above 80% of pool limit

```bash
# Quick CLI check
kubectl get pods -n production -w
kubectl top pods -n production --sort-by=cpu
kubectl get events -n production --sort-by='.lastTimestamp' | tail -20
```

---

## Common Deployment Issues

### Deployment Stuck in Pending

```bash
kubectl describe deployment myapp -n production
kubectl get pods -n production | grep Pending
kubectl describe pod <pending-pod> -n production
# Check Events section for: insufficient CPU, node selector mismatch, PVC unbound
```

### Helm Upgrade Fails Mid-Deploy

```bash
# Check what state the release is in
helm status myapp -n production

# If stuck in pending-upgrade, rollback
helm rollback myapp -n production

# If rollback also fails, manually reset release state
kubectl delete secret sh.helm.release.v1.myapp.v<N> -n production
```

### New Pods Not Receiving Traffic

```bash
# Confirm readiness probe is passing
kubectl describe pod <new-pod> -n production | grep -A10 Readiness

# Check endpoints are populated
kubectl get endpoints myapp -n production

# Describe service
kubectl describe svc myapp -n production
```

### Database Migration Fails

```bash
# Check migration job logs
kubectl logs job/db-migrate -n production

# Common fix: migration conflicts → fix SQL, rebuild image, re-run job
kubectl delete job db-migrate -n production
kubectl apply -f k8s/jobs/db-migrate.yaml -n production
```
