# 0013. Observability: cost first, app logs to CloudWatch, alarms on AWS metrics

- **Status:** Proposed
- **Date:** 2026-12-19

## Context

A session lasts two or three hours, and the Free plan's credits pay for it.
Observability has to show what the session measures, and alert on what
would matter in production, without costing more than the workload.

The options:

- **Container Insights,** with the CloudWatch Observability add-on. It
  gives pod and node metrics, but it is charged per observation, and it adds
  a DaemonSet to every node.
- **Prometheus and Grafana in the cluster.** Free, but they need far more
  memory than a `t4g.small` has to spare.
- **App logs to CloudWatch,** with a small log shipper, and **alarms on the
  metrics AWS already publishes** for the ALB, RDS and ElastiCache.

The ECS baseline has these alarms: ALB 5xx, target 5xx, p95 latency,
healthy tasks, task CPU and memory, database CPU, free storage and
connections, and cache CPU and memory.

## Decision

- **No Container Insights** and no Prometheus. EKS control plane logs stay
  off.
- **App logs:** Fluent Bit as a DaemonSet, through Argo CD, sending
  container logs to `/eksp-platform/containers`, kept 7 days. Its Pod
  Identity role can write only to log groups named `/eksp-*`. Terraform
  creates the log group, so it is destroyed with the platform.
- **Alarms** to the existing `eksp-alerts` topic, made by Terraform in a
  new `observability` module:
  - ALB 5xx, target 5xx, p95 `TargetResponseTime`, and `HealthyHostCount`
    below 1
  - RDS CPU, free storage and connections
  - Valkey CPU and memory
- **Cost:** a cost alarm already exists in the account root (the budget).
  The M3 sessions record what each session cost.

## Consequences

- The baseline's task CPU and memory alarms have no free equivalent here.
  Without Container Insights there are no pod metrics in CloudWatch.
  `kubectl top` is the way to see them during a session, so the cluster
  gets the `metrics-server` EKS add-on, on the system node.
- 9 alarms at $0.10 a month each, prorated: about $0.001 an hour.
- Log ingestion at $0.57 a GB; a session writes a few MB.
- Fluent Bit adds a DaemonSet to every node. Measured against the headroom
  in [ADR 0004](0004-free-plan-refusals.md).

## How it held up

To be filled in after the M3 sessions.
