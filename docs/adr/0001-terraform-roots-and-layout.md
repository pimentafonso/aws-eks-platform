# 0001. Terraform, with an always-on account root and a session-only platform root

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

This is the fourth project in the portfolio.
[aws-ha-web-platform](https://github.com/pimentafonso/aws-ha-web-platform)
uses CloudFormation;
[aws-event-driven-orders](https://github.com/pimentafonso/aws-event-driven-orders)
and
[aws-hub-spoke-network-lab](https://github.com/pimentafonso/aws-hub-spoke-network-lab)
use Terraform. This one compares EKS with the HA platform's ECS Fargate, so
it has to be built, measured and destroyed many times: the EKS control plane
alone is $0.10 an hour (AWS Price List, 8 December 2026), and the account's
Free plan credits are finite. A few things must outlive every session: the
GitHub role, the permissions boundary, the budget and the reaper that deletes
a forgotten cluster.

Kubernetes adds a second layer of configuration. Terraform can install
Helm charts, but then a change to an in-cluster component is a Terraform
apply, and the GitOps flow the client is asking about is not exercised.

## Decision

Terraform 1.10 or later with `hashicorp/aws` 6.x, reusing the network lab's
layout and the orders project's module style:

| Root | Lifetime | Applied by | Holds |
|---|---|---|---|
| `infra/account` | always on, about $0 | an administrator, locally | state access, plan role, boundary, budget, reaper |
| `infra/platform` | one session | `scripts/platform.sh`, locally | VPC, EKS, node IAM, RDS, the AWS side of the controllers, Argo CD's bootstrap |

`infra/modules/` holds one module per concern (`network`, `cluster`,
`data`, `observability`), called only from `infra/platform`.

Terraform stops at the cluster boundary: it creates the AWS resources and
the Pod Identity associations, and installs Argo CD with one Helm release.
Everything else inside the cluster (Karpenter's node pools, the Load
Balancer Controller, the app) is in `k8s/`, and Argo CD syncs it from this
repository.

## Consequences

- One environment, not dev and prod. Its size is set for measurement, not
  production, and the README says so.
- Every deploy and destroy is a deliberate local command, with a session
  length (ADR 0002).
- Each resource Terraform creates carries `Project` and `ExpiresAt` through
  the provider's `default_tags`; `expires_at` has no default.
- Resources created by controllers inside the cluster do not get Terraform's
  tags. Each controller is configured to add them, and destroy has to remove
  those resources before the cluster (ADR 0008).

## How it held up

To be filled in after M2.
