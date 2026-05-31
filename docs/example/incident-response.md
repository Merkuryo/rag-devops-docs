# Incident Response Guide

## Overview

This guide defines the incident response process for all production services. It covers severity
classification, initial response steps, communication templates, escalation paths, and
post-incident procedures. Every on-call engineer must be familiar with this document before
taking their first shift.

---

## Incident Severity Levels

### P0 — Critical (Complete Outage)

**Definition:** Total loss of a revenue-generating or user-facing service. Data loss or security
breach in progress.

**Response time:** Page immediately. Acknowledge within **5 minutes**. War room within **15 minutes**.

**Examples:**
- Payment processing down
- Authentication service unavailable (all users locked out)
- Database corruption or unrecoverable failure
- Active security breach / unauthorized data access
- All API endpoints returning 5xx

**On-call action:** Wake up the entire incident response team. Executive notification required.

---

### P1 — High (Severe Degradation)

**Definition:** Major feature is broken or performance is severely degraded affecting a large
percentage of users. Partial data loss risk.

**Response time:** Acknowledge within **15 minutes**. Mitigate within **1 hour**.

**Examples:**
- Checkout flow broken for >20% of users
- API latency >5x normal for core endpoints
- Background job queue fully backed up (>10k pending jobs)
- Primary database read replica lag >30 seconds

**On-call action:** Page primary on-call and secondary. Start war room if not resolved in 20 min.

---

### P2 — Medium (Significant Impact)

**Definition:** Non-critical feature degraded or broken. No data loss. Workaround exists.

**Response time:** Acknowledge within **30 minutes**. Resolve within **4 hours** during business hours.

**Examples:**
- Search functionality returning incorrect results
- Email notifications delayed by >30 minutes
- Admin dashboard inaccessible
- Non-critical third-party integration down

**On-call action:** Page primary on-call only. Notify team lead via Slack.

---

### P3 — Low (Minor Issue)

**Definition:** Minor bug or cosmetic issue with minimal user impact. Service is operational.

**Response time:** Acknowledge within **2 hours** during business hours.

**Examples:**
- UI rendering bug affecting edge-case browsers
- Scheduled report delayed
- Minor metric discrepancy in dashboard

**On-call action:** Create Jira ticket. No page required. Fix in next sprint or hotfix cycle.

---

## Initial Response Steps

### Step 1 — Acknowledge

Acknowledge the alert in PagerDuty immediately to stop escalation. Even if you don't know the
cause yet, acknowledging buys time and signals you are investigating.

### Step 2 — Assess

Within the first 5 minutes, determine:

- Is this a real incident or a false alarm?
- What is the blast radius? (which services, which users, which regions?)
- What is the severity? (use the P0–P3 definitions above)

```bash
# Quick health check across services
curl -sf https://api.company.com/health | jq .
curl -sf https://www.company.com/status | jq .

# Check recent deployments
kubectl rollout history deployment --all-namespaces | tail -20

# Check error rates in Grafana
# Dashboard: Production Overview → Error Rate (5xx)
```

### Step 3 — Communicate

Post in `#incidents` Slack channel within **10 minutes** using the communication template below.
Do not wait until you have a root cause — early communication is critical.

### Step 4 — Investigate

Start systematic investigation (see Investigation Checklist below). Do not skip steps — the root
cause is often not where you first look.

### Step 5 — Mitigate

Apply the fastest available mitigation, even if it is not a permanent fix:

- Rollback the last deployment
- Scale up affected service
- Reroute traffic away from degraded region
- Toggle a feature flag off

### Step 6 — Resolve

Confirm resolution with metrics and user reports before closing the incident.

### Step 7 — Document

Within 24 hours, file a Post-Incident Review (PIR). P0 and P1 require a full blameless
post-mortem within 5 business days.

---

## On-Call Responsibilities

**Primary on-call:**
- Acknowledges pages within 5 minutes (P0/P1) or 15 minutes (P2)
- Owns communication to stakeholders
- Coordinates the response team
- Writes incident timeline in real time
- Files the post-incident ticket

**Secondary on-call:**
- Available if primary is unreachable or needs support
- Takes over if primary is overwhelmed (two simultaneous incidents)
- Reviews and approves rollbacks during P0

**Engineering manager (P0 only):**
- Notified automatically by PagerDuty for P0
- Authorizes database restores and emergency infrastructure changes
- Communicates with C-suite if needed

---

## Communication Templates

### Slack — Initial Incident Post

```
🚨 INCIDENT [P1] — Checkout flow degraded
Time detected: 14:32 UTC
Affected: ~25% of checkout attempts failing with 502
Impact: Users unable to complete purchases
Current status: Investigating
IC (Incident Commander): @yourname
War room: #incident-2024-0315
Updates every: 15 minutes
```

### Slack — Update Post

```
📊 INCIDENT UPDATE [P1] — 14:47 UTC (+15min)
Status: Identified root cause
Root cause: Deployment myapp v2.3.1 introduced a null pointer in payment handler
Action: Rolling back to v2.3.0
ETA to resolution: ~10 minutes
```

### Slack — Resolution Post

```
✅ INCIDENT RESOLVED [P1] — 14:58 UTC
Duration: 26 minutes
Root cause: Null pointer in payment handler introduced in v2.3.1
Fix applied: Rolled back to v2.3.0
Impact: ~12% of checkout sessions failed during window
Follow-up: PIR scheduled for 2024-03-16 10:00 UTC
Ticket: INFRA-4521
```

### Status Page Template (Statuspage.io)

**Investigating:**
> We are investigating reports of elevated error rates affecting the checkout service.
> Our engineering team is actively working to identify the cause. We will provide
> an update within 15 minutes.

**Identified:**
> We have identified the root cause as a recent deployment introducing a service
> regression. We are rolling back now and expect restoration within 10 minutes.

**Resolved:**
> This incident has been resolved. Checkout service is operating normally.
> We apologize for the disruption and will publish a full post-mortem within 5 days.

---

## Investigation Checklist

Work through this list systematically. Do not skip steps.

- [ ] Check recent deployments (last 2 hours) — `kubectl rollout history` or CI/CD dashboard
- [ ] Check infrastructure changes — Terraform runs, node replacements, auto-scaling events
- [ ] Check application error logs — Datadog, CloudWatch, or `kubectl logs`
- [ ] Check database health — connection pool saturation, slow query log, replication lag
- [ ] Check external dependencies — third-party APIs, payment processors, CDN
- [ ] Check certificate expiry — `openssl s_client -connect api.company.com:443`
- [ ] Check DNS resolution — `dig api.company.com` from multiple regions
- [ ] Check resource exhaustion — CPU, memory, disk on all affected nodes
- [ ] Check network policies — recent security group or firewall changes
- [ ] Check feature flags — recently enabled flags in LaunchDarkly/Unleash

---

## Escalation Paths

| Situation | Escalate To | How |
|---|---|---|
| Primary on-call unreachable | Secondary on-call | PagerDuty escalation (auto after 10 min) |
| P0 not mitigated in 30 min | Engineering Manager | PagerDuty + direct call |
| Data loss confirmed | CTO + Legal | Direct call + email |
| Security breach suspected | Security team lead | Dedicated security PagerDuty policy |
| Third-party vendor issue | Vendor support + CSM | Support portal + account manager |
| Database corruption | DBA on-call + VP Eng | Direct call |

---

## War Room Setup

For P0 and unresolved P1 incidents, open a dedicated war room:

1. Create a dedicated Slack channel: `#incident-YYYY-MMDD-shortname`
2. Invite: IC (Incident Commander), relevant engineers, team lead, EM (P0 only)
3. Pin the incident timeline message at the top
4. Start a Zoom/Meet call — link pinned in channel
5. Assign roles:
   - **IC:** Coordinates, communicates, keeps timeline
   - **Tech Lead:** Drives technical investigation and fix
   - **Scribe:** Documents all findings and actions in real time
   - **Comms:** Updates Slack, status page, and stakeholders

6. War room rules:
   - No blame language
   - All significant actions logged with timestamp
   - No changes without IC approval (P0)
   - Regular updates every 15 minutes to `#incidents`

---

## Runbook Links

| Service | Runbook |
|---|---|
| Kubernetes | `docs/kubernetes-runbook.md` |
| Database (PostgreSQL) | `docs/postgres-runbook.md` |
| Nginx / Ingress | `docs/nginx-runbook.md` |
| Redis / Cache | `docs/redis-runbook.md` |
| CI/CD Pipeline | `docs/cicd-runbook.md` |
| Deployment | `docs/deployment-guide.md` |
| SSL / TLS Certs | `docs/ssl-cert-runbook.md` |

---

## Post-Incident Steps

### Within 24 Hours

- [ ] Write incident timeline in Jira (INFRA project)
- [ ] Tag all related commits, PRs, and deployments in the ticket
- [ ] Notify affected customers if SLA was breached
- [ ] Update status page to "Resolved" with summary
- [ ] Schedule post-mortem meeting (P0/P1)

### Post-Mortem Template (P0/P1)

**Incident Summary:** One paragraph describing what happened, duration, and impact.

**Timeline:** Chronological list of events with timestamps.

**Root Cause:** Technical root cause with contributing factors.

**Detection:** How was it detected? Alert, customer report, monitoring?

**Response:** What worked well? What could have been faster?

**Action Items:** Concrete, assigned, time-bound items to prevent recurrence.

**Lessons Learned:** What does the team know now that it did not know before?

---

## SLO / SLA Reference

| Service | SLO Target | Error Budget (30 days) | SLA (customer-facing) |
|---|---|---|---|
| API (all endpoints) | 99.9% availability | 43.8 minutes downtime | 99.5% |
| Checkout flow | 99.95% success rate | 21.9 minutes downtime | 99.9% |
| Authentication | 99.99% availability | 4.4 minutes downtime | 99.9% |
| Background jobs | 99.5% completion rate | 3.6 hours latency | N/A |
| Data pipeline | 99.0% daily completion | 7.3 hours delay | N/A |

SLO burn rate alerts:
- **Fast burn (1h window):** 14x burn rate → Page immediately
- **Slow burn (6h window):** 5x burn rate → Ticket + Slack alert
- **Monthly review:** SLO report shared with engineering leadership every first Monday

---

## Contact Directory

| Role | Name | PagerDuty | Slack |
|---|---|---|---|
| Primary On-Call | (rotation) | auto-escalate | @oncall-primary |
| Secondary On-Call | (rotation) | auto-escalate | @oncall-secondary |
| Platform Team Lead | (see team page) | direct schedule | @platform-lead |
| Security On-Call | (rotation) | security policy | @security-oncall |
| DBA On-Call | (rotation) | database policy | @dba-oncall |
