# Measurements

A dated log of what I measured on real AWS, with the commands I used. Only
numbers I measured go here, each with a link to its raw report in
[`results/`](results/). Spend comes from Cost Explorer (`UnblendedCost`,
record type `Usage`, filtered on the `Project` tag) and is dated when read,
because billing lags by hours. Failures are recorded with the rest.

Environment unless stated: one AWS account on the AWS Free plan, Region
eu-west-1, AWS CLI 2.39.0 with an `aws login` profile, from my laptop in
Lisbon.

## M0: Free plan checks, 8 December 2026

### Account facts (read-only, free)

`python scripts/freeplan_checks.py --save docs/results facts`, 11:27 UTC
([report](results/m0-freeplan-checks-2026-12-08.md)):

- Free plan active, **$192.05** of credits left, plan ends **25 April 2027
  15:59 UTC**.
- Free Tier eligible types: `t4g.micro` and `t4g.small` (arm64);
  `t3.micro`, `t3.small`, `t8i.micro`, `t8i.small`, `c7i-flex.large` and
  `m7i-flex.large` (x86_64). Without prefix delegation the VPC CNI allows
  4 pods on a `t4g.micro` (2 ENIs × 2 addresses) and 11 on a `t4g.small`
  (3 ENIs × 4), by the formula ENIs × (addresses − 1) + 2. M2 measures it.
- EKS: 1.37 (default), 1.36 and 1.35 in standard support; 1.37's ends on
  1 December 2027.
- Quotas: 32 vCPUs of Spot, 16 vCPUs of On-Demand standard instances.

### List prices used for the checks

AWS Price List API, eu-west-1, read on 8 December 2026:

| Item | Price |
|---|---|
| EKS cluster | $0.10 per hour |
| EKS Auto Mode management, `t4g.medium` (smallest Graviton size listed) | $0.00442 per hour |
| `t4g.micro`, `t4g.small` On-Demand | $0.0092, $0.0184 per hour |
| Public IPv4 address | $0.005 per hour |
| FIS action | $0.10 per action-minute |
| EKS Capabilities: Argo CD | $0.031622 per capability hour, $0.001568 per Application hour |

No Auto Mode management price is listed for `t4g.micro` or `t4g.small`.

### Billable checks

One session, 11:31 to 11:56 UTC, run with `scripts/freeplan_checks.py`
([report](results/m0-freeplan-checks-2026-12-08.md)) and `kubectl` 1.37.3 for
the Auto Mode node test ([event log](results/m0-automode-2026-12-08.log)).
Every resource carried `Project=aws-eks-platform` and an `ExpiresAt` two
hours ahead. The reaper does not exist yet, so I watched each one.

| # | Check | Result | Exact answer |
|---|---|---|---|
| 3 | Launch `t4g.micro`, no public IP, terminate at once | **accepted** | running after 5 s |
| 3 | Launch `t4g.small`, the same | **accepted** | running after 5 s |
| 4 | Launch `t4g.small` as Spot (one-time) | **accepted** | running after 6 s, lifecycle `spot` |
| - | Launch `t4g.medium`, a control: not Free Tier eligible | **refused** | `InvalidParameterCombination`: *"The specified instance type is not eligible for Free Tier. For a list of Free Tier instance types, run 'describe-instance-types' with the filter 'free-tier-eligible=true'."* |
| 5 | FIS: create a template with one `aws:fis:wait` action | **refused** at the template, so nothing ran | `SubscriptionRequiredException`: *"The AWS Access Key Id needs a subscription for the service"* |
| 1 | Create an EKS Auto Mode cluster (1.37, default VPC, 2 AZs) | **accepted** | `ACTIVE` after 626 s; platform `eks.9` |
| 1 | Auto Mode: a NodePool and a pod pinned to `t4g.small` | **no node** | NodePool event `NoCompatibleInstanceTypes`: *"NodePool requirements filtered out all compatible available instance types"*; the pod stayed `Pending` for 4 minutes with no NodeClaim |
| 1 | Auto Mode: the same with `t4g.medium` | **refused** at launch | NodeClaim `Launched=Unknown`, reason `FreeTierIneligible`: *"The specified instance type is not eligible for Free Tier"*; Karpenter recreated the NodeClaim every few seconds until I deleted the NodePool |
| 2 | Create a standard EKS cluster | not run | test 1 already showed that the account can create a cluster; skipped, saving about $0.04 |

What it means:

- **EKS is allowed.** Cluster creation, the Auto Mode control plane and its
  built-in components (load balancer controller, EBS CSI, the system
  NodePool) all came up.
- **Auto Mode cannot run a node on this account.** Its supported types do
  not include `t4g.micro` or `t4g.small`, the only Free Tier Graviton types,
  and the Free plan refuses every type it does support that I tried. The
  design uses self-managed Karpenter on `t4g.small`
  ([ADR 0004](adr/0004-free-plan-refusals.md)).
- **Spot is allowed** on a Free Tier type.
- **FIS is not**, as AWS documents. Node loss in M4 is simulated with
  `aws ec2 terminate-instances` from outside Kubernetes.
- **Managed Argo CD was not tested.** AWS's documentation lists IAM Identity
  Center as a prerequisite for the EKS Argo CD capability, and enabling
  Identity Center with Organizations would take the account off the Free
  plan.

Timings: the Auto Mode cluster took 626 s to become `ACTIVE` and 152 s to
delete. These are for a cluster with no nodes, in the default VPC, and are
not M2's apply and destroy times.

### Teardown and leftovers

`eks-delete`, then `cleanup` (the three IAM roles), then `leftovers`, which
found 0 resources at 11:55:28 UTC. A broader manual sweep at 11:56 found no
instance, open Spot request, launch template or volume created that day, no
non-default security group or ENI in the default VPC, no load balancer, EKS
cluster, EKS instance profile, `/aws/eks` log group, FIS template or customer
managed KMS key created that day.

One thing went wrong in the sweep: Git Bash turned the log group prefix
`/aws/eks` into a Windows path, and the CLI refused it. Re-run with
`MSYS_NO_PATHCONV=1` it found nothing. `scripts/lib.sh` now sets that
variable for every script.

### Spend

Credits read **$192.05** before the session (11:31 UTC) and the same after
(11:56 UTC). Billing lags by hours, so this says nothing yet. From the list
prices above the session should cost about **$0.04**: 20 minutes of control
plane (11:35 to 11:55) at $0.10 an hour, plus about 3 instance-minutes. The
billed figure from Cost Explorer will be added here once it is final.
