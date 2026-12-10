# aws-eks-platform

Should a team running on ECS Fargate move to EKS? This project answers with
measurements: the notes API from
[aws-ha-web-platform](https://github.com/pimentafonso/aws-ha-web-platform)
runs on EKS (Karpenter, Argo CD, the AWS Load Balancer Controller, RDS), and
deploy time, scaling speed, failure behaviour, operational effort and cost are
measured against the same app on ECS.

> **Status:** M1 done (8 December 2026). Only the always-on account root
> is deployed (about $0 a month, below). The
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
| M0 | Repository bootstrap; Free plan checks, results in [measurements](docs/measurements.md) | done: checks run 8 Dec, about $0.04 estimated; credits fell $0.05 that day, Cost Explorer not yet showing it |
| M1 | Account root: state bucket, GitHub plan role in a permissions boundary, budget, reaper | done 8 Dec: applied in 30 s, no refusals; reaper released a test Elastic IP 9 min 23 s after expiry; about $0.01 |
| M2 | VPC and EKS with access entries, Pod Identity and Karpenter; apply and destroy times; reaper test on a forgotten cluster | done 8 and 9 Dec: deploy 11 to 12 min, clean destroy 6 min; Karpenter node Ready in 35 to 38 s, Spot every time; reaper cleared a forgotten cluster 17 min 25 s after expiry, and 25 min 5 s in a retest of its fix; about $0.58 |
| M3 | The app through Argo CD behind an ALB, with RDS; p50/p95/p99 latency with k6 | |
| M4 | Failure and scaling tests, and Karpenter's pending-pod-to-ready-node time | |
| M5 | Cluster version upgrade under k6 load | |
| M6 | ECS vs EKS comparison, write-up, billed cost | |

## What the Free plan allows

Tested on 8 December 2026, each with the smallest test that answers the
question ([measurements](docs/measurements.md#m0-free-plan-checks-8-december-2026),
[ADR 0004](docs/adr/0004-free-plan-refusals.md)):

| | Result | How the design changed |
|---|---|---|
| EKS cluster | allowed | |
| EKS Auto Mode | cluster allowed, but **no node can launch**: `t4g.small` is not an Auto Mode type, and `t4g.medium` is refused as `FreeTierIneligible` | self-managed Karpenter |
| Graviton types | `t4g.micro` and `t4g.small` only | nodes are `t4g.small` |
| Spot | allowed | Spot with On-Demand fallback |
| FIS | refused: `SubscriptionRequiredException` | node loss simulated with `aws ec2 terminate-instances` |
| Managed Argo CD | not tested: needs IAM Identity Center, which ends the Free plan | self-hosted Argo CD |

The plan ends on **25 April 2027**, or sooner if the credits ($192.05 on
8 December) run out; the milestones are planned to finish well before then.

## Repository layout

```
app/                Node.js notes API, copied from aws-ha-web-platform (see app/README.md)
infra/account/      always-on account root: boundary, plan role, alerts, budget, reaper
infra/platform/     M2: session-only platform root
infra/modules/      network, cluster, data, observability
k8s/                what Argo CD syncs into the cluster
loadtest/           k6 latency script, the same as the HA platform's
scripts/            deploy, destroy, checks and lint scripts
src/reaper/         TTL reaper Lambda function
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

## The always-on account root

`infra/account` stays deployed between sessions. It holds the permissions
boundary every role in this project carries, the read-only role pull
requests plan with, the alert topic, the budget, and the TTL reaper
([ADR 0002](docs/adr/0002-session-only-platform-and-safety-net.md),
[ADR 0003](docs/adr/0003-state-and-github-access.md)).

**What it costs.** List prices for eu-west-1 from the AWS Price List, read
on 8 December 2026, for a month of 2,920 reaper runs of about 3 s at 256 MB:

| Item | List price | A month |
|---|---|---|
| Lambda (arm64) | $0.20 per million requests, $0.0000133334 per GB-s | about $0.03 (2,920 requests, ~2,200 GB-s) |
| EventBridge Scheduler | first 14 million invocations free | $0 |
| SNS topic and email | first 1 million requests and 1,000 emails free | $0 |
| CloudWatch Logs, 30 days | $0.57 per GB ingested, $0.03 per GB-month | under $0.001 (~1.5 MB) |
| AWS Budgets, no actions | $0.00 per budget-day | $0 |
| IAM roles and policies | free | $0 |
| S3 state bucket | $0.023 per GB-month, $0.005 per 1,000 PUT/LIST | under $0.01 |

About **$0.04 a month at list price**, and $0 for Lambda once its always-free
tier (1 million requests and 400,000 GB-s a month, from the Lambda pricing
page; the Price List does not carry it) is applied. On the Free plan any
charge comes out of the credits.

**Setting it up**, once per account, as an administrator:

```sh
export AWS_PROFILE=<admin profile>
bash scripts/bootstrap-state.sh                         # state bucket
ALERT_EMAIL=<address> bash scripts/account.sh apply     # boundary, plan role, reaper, budget
```

Then confirm the SNS subscription email. The budget filters on the `Project`
cost allocation tag, which is already active in this account. Pull requests
plan with the repository secrets `AWS_ACCOUNT_ID` and `ALERT_EMAIL`.

**The reaper** runs every 15 minutes and deletes this project's billable
resources once their `ExpiresAt` tag (or their cluster's) has passed, or 10
hours after they were created. It can only delete what carries
`Project=aws-eks-platform`. It also runs locally:

```sh
.venv/Scripts/python src/reaper/handler.py --list      # every billable project resource
.venv/Scripts/python src/reaper/handler.py --dry-run   # what a run would delete now
```

## The session-only platform

![The VPC, EKS cluster, system node and Karpenter nodes, with the account root beside them](docs/architecture.svg)

`infra/platform` exists only during a session. It is a VPC with a NAT
instance, an EKS 1.37 cluster with access entries and Pod Identity, one
On-Demand system node for the cluster's own components, and Karpenter,
which launches Spot `t4g.small` nodes as pods need them
([ADR 0005](docs/adr/0005-nat-instance.md) to
[ADR 0008](docs/adr/0008-teardown-order.md)).

**What it costs.** List prices for eu-west-1, read on 8 December 2026:

| Item | List price | Running |
|---|---|---|
| EKS control plane | $0.10 per hour | $0.10 |
| System node, `t4g.small` On-Demand | $0.0184 per hour | $0.0184 |
| NAT instance, `t4g.micro`, and its public IPv4 address | $0.0092 + $0.005 per hour | $0.0142 |
| Karpenter node, `t4g.small` Spot | $0.0090 to $0.0101 per hour | about $0.0095 each |
| gp3 disks, about 48 GB | $0.088 per GB-month | about $0.006 |

About **$0.15 an hour** with one Karpenter node. Measured on 8 and 9
December ([measurements](docs/measurements.md#m2-vpc-eks-and-karpenter-8-and-9-december-2026)):
a deploy takes 11 to 12 minutes, most of it the control plane; a pending
pod gets a new Spot node and is Ready in 35 to 38 s; a clean destroy takes
6 minutes.

**Running a session**, after the account root:

```sh
export AWS_PROFILE=<profile>
bash scripts/platform.sh deploy 3      # expires in 3 hours; the reaper deletes it after that
bash scripts/platform.sh status
bash scripts/platform.sh extend 2      # move the expiry to 2 hours from now
bash scripts/platform.sh destroy       # load balancers, Karpenter's nodes, terraform destroy, leftover check
```

## Decisions

See [docs/adr](docs/adr/README.md).

## Licence

[MIT](LICENSE)
