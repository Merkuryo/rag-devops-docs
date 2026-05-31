# Kubernetes Operations Runbook

## Overview

This runbook covers day-to-day Kubernetes operations for the production cluster. It is intended
for on-call engineers and platform team members managing workloads on Kubernetes 1.28+.
All commands assume `kubectl` is configured with the correct context and sufficient RBAC
permissions. Always confirm your active context before running destructive operations.

```bash
kubectl config current-context
kubectl config get-contexts
kubectl config use-context production-eks-us-east-1
```

---

## Prerequisites

- `kubectl` >= 1.28
- `helm` >= 3.13
- Cluster-admin or namespace-scoped role depending on operation
- Access to Lens, k9s, or equivalent cluster UI (optional but recommended)
- VPN connected for private clusters

Verify cluster connectivity:

```bash
kubectl cluster-info
kubectl get nodes -o wide
kubectl get namespaces
```

---

## Common Operations

### Scale a Deployment

Scale up or down any deployment manually:

```bash
# Scale to 5 replicas
kubectl scale deployment/myapp --replicas=5 -n production

# Scale to zero (maintenance mode)
kubectl scale deployment/myapp --replicas=0 -n production

# Verify scaling completed
kubectl rollout status deployment/myapp -n production
kubectl get pods -l app=myapp -n production
```

### Rolling Restart

Trigger a rolling restart without changing the image (picks up new ConfigMaps/Secrets):

```bash
kubectl rollout restart deployment/myapp -n production

# Watch the rollout progress
kubectl rollout status deployment/myapp -n production --timeout=5m

# Check that all new pods are Running
kubectl get pods -l app=myapp -n production -w
```

### Rollback a Deployment

```bash
# View rollout history
kubectl rollout history deployment/myapp -n production

# View details of a specific revision
kubectl rollout history deployment/myapp -n production --revision=3

# Rollback to the previous revision
kubectl rollout undo deployment/myapp -n production

# Rollback to a specific revision
kubectl rollout undo deployment/myapp --to-revision=2 -n production

# Confirm the rollback succeeded
kubectl rollout status deployment/myapp -n production
```

### Update a Deployment Image

```bash
# Update the image for a specific container
kubectl set image deployment/myapp app=myregistry.io/myapp:v2.3.1 -n production

# Annotate the change for history
kubectl annotate deployment/myapp kubernetes.io/change-cause="Deploy v2.3.1 - hotfix #1234" -n production

# Monitor the rollout
kubectl rollout status deployment/myapp -n production
```

### HorizontalPodAutoscaler

```bash
# View current HPA status
kubectl get hpa -n production
kubectl describe hpa myapp -n production

# Temporarily override HPA min/max (use carefully)
kubectl patch hpa myapp -n production -p '{"spec":{"minReplicas":3,"maxReplicas":20}}'
```

---

## Troubleshooting

### CrashLoopBackOff

A pod is repeatedly crashing. Steps to diagnose:

```bash
# List pods and identify the crashing one
kubectl get pods -n production

# Get detailed pod events
kubectl describe pod myapp-6b9d4f7c8-xr2qt -n production

# Read current logs
kubectl logs myapp-6b9d4f7c8-xr2qt -n production

# Read logs from the previous (crashed) container instance
kubectl logs myapp-6b9d4f7c8-xr2qt -n production --previous

# Stream logs live
kubectl logs -f myapp-6b9d4f7c8-xr2qt -n production
```

**Common causes:**
- Application startup error (check logs for stack trace)
- Missing environment variable or Secret
- Misconfigured liveness probe triggering too early
- OOM kill on startup (see OOMKilled section)

**Fix liveness probe timing:**

```yaml
livenessProbe:
  httpGet:
    path: /healthz
    port: 8080
  initialDelaySeconds: 30   # increase if app takes longer to start
  periodSeconds: 10
  failureThreshold: 3
```

### OOMKilled

The container exceeded its memory limit and was killed by the kernel:

```bash
# Confirm OOMKilled status
kubectl describe pod myapp-6b9d4f7c8-xr2qt -n production | grep -A5 "Last State"

# Check current resource usage
kubectl top pod -n production --sort-by=memory

# Check current limits
kubectl get pod myapp-6b9d4f7c8-xr2qt -n production -o jsonpath='{.spec.containers[*].resources}'
```

**Resolution — increase memory limit:**

```bash
kubectl set resources deployment/myapp \
  --limits=memory=512Mi \
  --requests=memory=256Mi \
  -n production
```

Or edit the deployment directly:

```bash
kubectl edit deployment myapp -n production
```

### ImagePullBackOff

Kubernetes cannot pull the container image:

```bash
kubectl describe pod myapp-6b9d4f7c8-xr2qt -n production | grep -A10 Events
```

**Common causes and fixes:**

```bash
# 1. Image tag does not exist — verify in registry
# 2. Private registry — check imagePullSecret exists
kubectl get secret regcred -n production

# Create pull secret if missing
kubectl create secret docker-registry regcred \
  --docker-server=myregistry.io \
  --docker-username=ci-robot \
  --docker-password=<TOKEN> \
  --docker-email=devops@company.com \
  -n production

# 3. Patch deployment to use the secret
kubectl patch deployment myapp -n production \
  -p '{"spec":{"template":{"spec":{"imagePullSecrets":[{"name":"regcred"}]}}}}'
```

### Pending Pods

Pods stuck in Pending state:

```bash
kubectl describe pod myapp-6b9d4f7c8-xr2qt -n production | grep -A20 Events
```

**Causes:**
- Insufficient CPU/memory on nodes → check node capacity
- Node selector or affinity rules not matching any node
- PVC not bound (see Storage section)
- Taints not tolerated

```bash
# Check node capacity and allocatable resources
kubectl describe nodes | grep -A5 "Allocatable"
kubectl top nodes

# Check if taints are blocking scheduling
kubectl describe nodes | grep -i taint
```

---

## Resource Management

### View Resource Quotas

```bash
kubectl get resourcequota -n production
kubectl describe resourcequota production-quota -n production
```

### Apply LimitRange

```bash
kubectl get limitrange -n production
kubectl describe limitrange default-limits -n production
```

### Top Usage

```bash
# Pod CPU and memory
kubectl top pods -n production --sort-by=cpu
kubectl top pods -n production --sort-by=memory

# Node usage
kubectl top nodes
```

---

## Namespace Operations

```bash
# Create namespace with labels
kubectl create namespace staging
kubectl label namespace staging env=staging team=platform

# List all resources in a namespace
kubectl get all -n staging

# Delete namespace (DESTRUCTIVE — removes all resources inside)
kubectl delete namespace staging

# Set default namespace for your session
kubectl config set-context --current --namespace=production
```

---

## Secret Management

```bash
# Create a generic secret from literal values
kubectl create secret generic db-credentials \
  --from-literal=username=dbuser \
  --from-literal=password=S3cur3P@ssw0rd \
  -n production

# Create secret from file
kubectl create secret generic tls-cert \
  --from-file=tls.crt=./certs/server.crt \
  --from-file=tls.key=./certs/server.key \
  -n production

# View secret (base64 encoded)
kubectl get secret db-credentials -n production -o yaml

# Decode a secret value
kubectl get secret db-credentials -n production \
  -o jsonpath='{.data.password}' | base64 --decode

# Update a secret
kubectl create secret generic db-credentials \
  --from-literal=username=dbuser \
  --from-literal=password=NewP@ss! \
  -n production \
  --dry-run=client -o yaml | kubectl apply -f -
```

---

## ConfigMap Usage

```bash
# Create ConfigMap from literal
kubectl create configmap app-config \
  --from-literal=LOG_LEVEL=info \
  --from-literal=CACHE_TTL=300 \
  -n production

# Create ConfigMap from file
kubectl create configmap nginx-config \
  --from-file=nginx.conf=./config/nginx.conf \
  -n production

# View ConfigMap
kubectl get configmap app-config -n production -o yaml

# Edit in place
kubectl edit configmap app-config -n production

# Rolling restart after ConfigMap change
kubectl rollout restart deployment/myapp -n production
```

---

## Network Policies

```bash
# List all NetworkPolicies
kubectl get networkpolicy -n production

# Describe a policy
kubectl describe networkpolicy allow-ingress -n production

# Apply a deny-all default policy
kubectl apply -f - <<EOF
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: default-deny-all
  namespace: production
spec:
  podSelector: {}
  policyTypes:
  - Ingress
  - Egress
EOF
```

---

## Storage — PVC Operations

```bash
# List PersistentVolumeClaims
kubectl get pvc -n production

# Describe a PVC (check Bound status)
kubectl describe pvc data-myapp-0 -n production

# List PersistentVolumes
kubectl get pv

# Expand a PVC (storage class must support expansion)
kubectl patch pvc data-myapp-0 -n production \
  -p '{"spec":{"resources":{"requests":{"storage":"20Gi"}}}}'

# Delete a stuck PVC (remove finalizer first)
kubectl patch pvc data-myapp-0 -n production \
  -p '{"metadata":{"finalizers":null}}'
kubectl delete pvc data-myapp-0 -n production
```

---

## Monitoring Commands

```bash
# Describe a pod for full event and status information
kubectl describe pod myapp-6b9d4f7c8-xr2qt -n production

# Get all events in a namespace sorted by time
kubectl get events -n production --sort-by='.lastTimestamp'

# Watch events in real time
kubectl get events -n production -w

# Tail logs across all pods matching a label
kubectl logs -l app=myapp -n production --tail=100 --follow

# Logs with timestamps
kubectl logs myapp-6b9d4f7c8-xr2qt -n production --timestamps=true

# Exec into a running container for debugging
kubectl exec -it myapp-6b9d4f7c8-xr2qt -n production -- /bin/sh

# Port-forward for local testing
kubectl port-forward svc/myapp 8080:80 -n production

# Copy files from/to a pod
kubectl cp production/myapp-6b9d4f7c8-xr2qt:/app/logs/error.log ./error.log
```

---

## Emergency Procedures

### Force Delete a Stuck Pod

```bash
# Graceful delete first
kubectl delete pod myapp-6b9d4f7c8-xr2qt -n production

# Force delete if still stuck (use only when node is confirmed unreachable)
kubectl delete pod myapp-6b9d4f7c8-xr2qt -n production \
  --grace-period=0 --force
```

### Cordon and Drain a Node

```bash
# Prevent new pods from scheduling on a node
kubectl cordon node-worker-03

# Evict all pods from the node (for maintenance or replacement)
kubectl drain node-worker-03 \
  --ignore-daemonsets \
  --delete-emptydir-data \
  --timeout=120s

# Uncordon after maintenance
kubectl uncordon node-worker-03
```

### Emergency Rollback — All Deployments in Namespace

```bash
# List all deployments
kubectl get deployments -n production

# Undo the last rollout for each critical deployment
kubectl rollout undo deployment/myapp -n production
kubectl rollout undo deployment/api-gateway -n production
kubectl rollout undo deployment/worker -n production

# Verify all are healthy
kubectl get pods -n production
```

### Namespace Resource Dump for Incident Investigation

```bash
kubectl get all,cm,secret,pvc,ingress,netpol,hpa \
  -n production -o yaml > production-state-$(date +%Y%m%d-%H%M%S).yaml
```
