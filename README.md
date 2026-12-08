# aws-eks-platform

Should a team running on ECS Fargate move to EKS? This project answers with
measurements: the notes API from
[aws-ha-web-platform](https://github.com/pimentafonso/aws-ha-web-platform)
runs on EKS (Karpenter, Argo CD, the AWS Load Balancer Controller, RDS), and
deploy time, scaling speed, failure behaviour, operational effort and cost are
measured against the same app on ECS.

> **Status:** M0 in progress (8 December 2026). Nothing is deployed. The
> summary for reviewers (problem, diagram, three measured results, billed
> cost, ADRs) replaces this note when M6 is done.

## The client problem

A client runs its services on ECS Fargate. Leadership wants to standardise on
Kubernetes and asks whether moving to EKS is worth it. The deliverable is an
ECS vs EKS comparison with measured numbers from both platforms, and a
recommendation, including when **not** to choose EKS.

Both platforms run on the same AWS account, on the AWS Free plan, in
eu-west-1, with the same app image and the same database class
(`db.t4g.micro`), so the comparison is like for like.

## Milestones

Each milestone is one pull request and, if it deploys, one session that ends
with a destroy and a leftover check.

| | Milestone | Status |
|---|---|---|
| M0 | Repository bootstrap; Free plan checks, results in [measurements](docs/measurements.md) | in progress: account facts read, billable checks next |
| M1 | Account root: state bucket, GitHub plan role in a permissions boundary, budget, reaper | |
| M2 | VPC and EKS with access entries, Pod Identity and Karpenter; apply and destroy times; reaper test on a forgotten cluster | |
| M3 | The app through Argo CD behind an ALB, with RDS; p50/p95/p99 latency with k6 | |
| M4 | Failure and scaling tests, and Karpenter's pending-pod-to-ready-node time | |
| M5 | Cluster version upgrade under k6 load | |
| M6 | ECS vs EKS comparison, write-up, billed cost | |

## What the Free plan allows

Checked on 8 December 2026 ([raw report](docs/results/m0-freeplan-checks-2026-12-08.md)):

- **Plan end:** 25 April 2027, with $192.05 of credits left. Every milestone
  is planned to finish well before then.
- **Graviton instance types:** only `t4g.micro` (1 GiB) and `t4g.small`
  (2 GiB) are Free Tier eligible.
- **EKS Auto Mode** lists no management price for `t4g.micro` or `t4g.small`
  in the AWS Price List; its smallest Graviton size is `t4g.medium`, which is
  not Free Tier eligible.
- Cluster creation, instance launches, Spot and FIS: to be tested.

## Repository layout

```
app/                Node.js notes API, copied from aws-ha-web-platform (see app/README.md)
infra/account/      M1: always-on account root
infra/platform/     M2: session-only platform root
infra/modules/      network, cluster, data, observability
k8s/                what Argo CD syncs into the cluster
loadtest/           k6 latency script, the same as the HA platform's
scripts/            deploy, destroy, checks and lint scripts
src/reaper/         M1: TTL reaper Lambda function
tests/unit/         Python unit tests
docs/               measurements, write-up, runbook, diagram
docs/adr/           architecture decision records
docs/results/       raw reports from real sessions
```

## Running the checks locally

Needs Terraform 1.10+, Python 3.13, Node.js 22 and Docker; TFLint, Checkov,
ShellCheck and kubeconform are optional locally and required in CI.

```sh
python -m venv .venv && .venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python -m pytest
pip install --user -r scripts/requirements-lint.txt   # separately: Checkov and pytest conflict
bash scripts/lint.sh
docker compose up -d --wait && (cd app && npm ci && npm test)
```

## Decisions

See [docs/adr](docs/adr/README.md).

## Licence

[MIT](LICENSE)
