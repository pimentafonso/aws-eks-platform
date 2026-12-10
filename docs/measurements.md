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

**Update, 8 December 17:56 UTC.** One Cost Explorer query
(`get-cost-and-usage`, 8 December, `UnblendedCost`, record type `Usage`,
filtered on `Project=aws-eks-platform`, grouped by usage type; $0.01) still
returned **$0.00**, marked estimated: the session's usage had not reached
Cost Explorer six hours later. The credit balance had fallen from $192.05 to
**$192.00** before 17:53 UTC, $0.05 against the $0.04 estimate, though the
balance is not broken down by project. The billed figure is still to come.

## M1: account root, 8 December 2026

### List prices

AWS Price List API, eu-west-1, read on 8 December 2026:

| Item | Price |
|---|---|
| Lambda, arm64 | $0.20 per million requests; $0.0000133334 per GB-s (first 7.5 billion GB-s) |
| EventBridge Scheduler | $0 for the first 14 million invocations a month, then $1.00 per million |
| SNS | first 1 million requests and 1,000 email notifications a month free |
| CloudWatch Logs | $0.57 per GB ingested; $0.03 per GB-month stored |
| KMS requests (the AWS managed SNS key) | $0.03 per 10,000 |
| AWS Budgets | $0.00 per budget-day (only action-enabled budgets past 62 budget-days are charged) |
| S3 Standard | $0.023 per GB-month; $0.005 per 1,000 PUT/LIST; $0.004 per 10,000 GET |
| Public IPv4 address, idle or in use | $0.005 per hour |
| Cost Explorer API | $0.01 per request |

### Apply

Credits before: **$192.00** (read before 17:53 UTC).

| Step | Started (UTC) | Took | Result |
|---|---|---|---|
| `scripts/bootstrap-state.sh` | 17:53:11 | 18.7 s | bucket created |
| `scripts/account.sh plan` | 17:54 | | 17 to add |
| `scripts/account.sh apply` | 17:54:37 | 30 s | 17 added; slowest were the Lambda function (15 s) and the budget (10 s) |

No refusals: the Free plan accepted the IAM roles and policies, the SNS
topic and email subscription, the budget, the Lambda function (arm64,
Python 3.13), the log group and the EventBridge Scheduler schedule.

### The reaper's permissions

The IAM policy simulator, on the deployed role with its boundary
([report](results/m1-reaper-policy-2026-12-08.md)): `eks:DeleteCluster`,
`eks:DeleteNodegroup`, `eks:DeleteFargateProfile`, `rds:DeleteDBInstance`,
`elasticloadbalancing:DeleteLoadBalancer`, `ec2:TerminateInstances`,
`ec2:ReleaseAddress` and `ec2:DeleteNatGateway` are allowed on a resource
tagged `Project=aws-eks-platform` and implicitly denied on one tagged with
another project. The simulator does not show that each service sends the
tag at request time; the M2 and M3 real tests do.

### Reaper test: one Elastic IP

([report](results/m1-reaper-eip-2026-12-08.md)) One unassociated Elastic IP
tagged with the project and an `ExpiresAt` of 18:00:59 UTC, left to the
schedule. The reaper's run at 18:10:18 released it at **18:10:21.7, 9 min 23 s
after expiry**, in one pass with no errors. The wait for the schedule was 9
min 19 s of that. A run with nothing to delete takes 2.9 s; this one took
3.8 s. The lab's equivalent test on 18 November took 9 min 45 s.

What this test shows: the deployed function runs, its schedule fires, it
reads every service it covers without an access error, and it deletes an
expired resource of its own project. What it does not show: deleting an
EKS cluster, Karpenter nodes, controller load balancers or an RDS instance
against real AWS. Moto covers those in the unit tests, and the M2 test on a
forgotten cluster is the real one.

### Leftovers and spend

Leftover check at 18:10:48 UTC: nothing billable
([report](results/m1-leftovers-2026-12-08.md)). The Resource Groups Tagging
API still listed the two M0 check instances, which EC2 no longer knows.

Credits after: **$192.00**. Expected spend for the session: about
**$0.011**, the Cost Explorer query ($0.01) and the Elastic IP for 14.4
minutes ($0.0012); the account root itself is within free tiers.

## M2: VPC, EKS and Karpenter, 8 and 9 December 2026

Four sessions: A (8 December, 21:08 to 23:07 UTC), B1, B2 and B3 (9
December). Terraform 1.17.1, `hashicorp/aws` 6.75.0, `hashicorp/helm`
3.3.0, kubectl 1.37.3, EKS 1.37, Karpenter 1.15.3. Each session's raw
reports are linked from its summary:
[A](results/m2-session-a-2026-12-08.md),
[B1](results/m2-session-b1-2026-12-09.md),
[B2](results/m2-session-b2-2026-12-09.md),
[B3](results/m2-session-b3-2026-12-09.md).

### List prices

AWS Price List API and Spot price history, eu-west-1, read on 8 December
2026 at 19:45 UTC:

| Item | Price |
|---|---|
| EKS control plane, standard support | $0.10 per hour |
| `t4g.small` On-Demand | $0.0184 per hour |
| `t4g.small` Spot, three AZs | $0.0090 to $0.0101 per hour |
| `t4g.micro` (NAT instance) | $0.0092 per hour |
| Public IPv4 address | $0.005 per hour |
| gp3 | $0.088 per GB-month |

A running platform with one Karpenter node is about **$0.15 an hour**:
the control plane $0.10, the system node $0.0184, the NAT instance and
its address $0.0142, one Spot node about $0.0095, and about 48 GB of disk
$0.006.

### Cost Explorer: M0 and M1

One query at 21:08 UTC on 8 December (`UnblendedCost`, daily, 1 to 8
December, record type `Usage`, filtered on `Project=aws-eks-platform`,
grouped by usage type; $0.01): **$0.00, estimated, every day**, with no
usage type listed.
The M0 instances and the M1 Elastic IP had not reached Cost Explorer by
then. Credits read $192.00.

### Apply

| | A, 8 Dec | B1, 9 Dec | B2, 9 Dec | B3, 9 Dec |
|---|---|---|---|---|
| `platform.sh deploy`, 56 resources | **730 s** | 701 s | 673 s | 725 s |

From session A's log, each resource's own create time:

| Component | Took |
|---|---|
| Network (VPC, subnets, NAT instance 14 s, routes) | about 22 s |
| EKS control plane | **8 min 34 s** |
| Add-ons before nodes (kube-proxy, vpc-cni, Pod Identity agent) | 24 s |
| System node group, one `t4g.small` | **2 min 8 s** |
| CoreDNS | 15 s |
| Karpenter controller (Helm, waits for the pod) | 9 s |
| NodePool and EC2NodeClass (Helm) | 1 s |

No Free plan or permission refusal in any apply.

### Karpenter: pending pod to Ready pod

`scripts/measure.py node-launch`: a Deployment of pause pods each asking
for 1 vCPU, so each needs a new node. Seven runs:

| Run | New nodes | Last pod Ready | Capacity |
|---|---|---|---|
| A, first node | 1 | 37 s | spot |
| A, scale-out | 3 | 38 s | spot ×3 |
| A, before setting B | 1 | 35 s | spot |
| A, before setting A | 1 | 35 s | spot |
| B1 | 2 | 38 s | spot ×2 |
| B2 | 2 | 36 s | spot ×2 |
| B3 (not saved; from the terminal) | 2 | 41 s | spot ×2 |

Spot was granted for all 11 Karpenter nodes, counting the pods-per-node
runs' nodes; the Free plan accepted `CreateFleet`. Consolidation removed
four empty nodes 2 min 4 s after their pods went.

### Pods per node

`scripts/measure.py pods-per-node`, 16 pods of 10m CPU and 16 MiB pinned
to one fresh Spot `t4g.small` (ADR 0007):

| Setting | Prefix delegation | maxPods | Allocatable memory | Pods on the node | Limit |
|---|---|---|---|---|---|
| C | on | 30 | 1,397,576 Ki | 30 | the cap |
| B | on | 110 | 1,397,576 Ki | 51 | memory |
| A | off | 11 | 1,397,576 Ki | 9 (A), 11 (B1) | the cap; slow to fill |

The kubelet's memory reservation was the same 476 MiB at every cap: ADR
0007's premise that it grows with `maxPods` does not hold for these nodes.
C ships.

### Destroy

| Attempt | Took | Result |
|---|---|---|
| A, 1 | 6 min 8 s | failed: Helm could not uninstall the node chart after the public route went |
| A, 2 | 27 min 39 s | billable resources gone; subnets blocked by three leaked CNI ENIs |
| A, 3 | 10 min 34 s | complete, after deleting the ENIs and EKS's cluster security group by hand |
| B1, 1 | 48 s | failed: I broke `leftovers.py` while it ran |
| B1, 2 | **356 s** | **complete, nothing left** |

Both faults are fixed: the Helm releases depend on the network, and the
boundary lets the CNI mark its ENIs delete-on-termination (ADR 0008). In
the clean destroy, `terraform destroy` took 337 s, of which the cluster 2
min 59 s and the system node group 2 min 6 s.

### Reaper test: a forgotten cluster

([report](results/m2-session-b2-2026-12-09.md),
[watch](results/m2-reaper-watch-2026-12-09T0308Z.md)) A full platform with
two Spot Karpenter nodes, expiry 03:08:54 UTC, left alone;
`scripts/leftovers.py watch` listed the billable kinds every minute.

| After expiry | |
|---|---|
| +1:23 | first scheduled run starts (03:10:17) |
| +2:08 | NAT instance gone |
| +8:15 | system node gone, with its node group |
| +10:12 | first run ends after 528 s and 26 passes, having asked EKS to delete the cluster |
| +14:22 | cluster gone |
| +16:23 | second run starts; terminates the Karpenter nodes in 45 s |
| **+17:25** | **nothing billable left** |

No errors in either run. The Karpenter nodes outlived their cluster by 7
minutes and left EKS's cluster security group behind, which blocked the
VPC's deletion until I deleted it by hand (03:48). The reaper now releases
a cluster's held resources in the pass that deletes the cluster.

**B3, the same test with that fix** ([report](results/m2-session-b3-2026-12-09.md),
[watch](results/m2-reaper-watch-2026-12-09T2003Z.md)), expiry 20:03:46 UTC:

| After expiry | |
|---|---|
| +6:31 | first run starts (20:10:17) |
| +6:38 | NAT instance shutting down |
| +13:49 | system node gone, with its node group |
| +15:20 | first run ends after 528 s and 26 passes; EKS refused the cluster while the node group was deleting |
| +21:31 | second run starts (20:25:17) |
| +22:01 | cluster `deleting` and the Karpenter nodes shutting down, in the same run |
| **+25:05** | **cluster gone: nothing billable left** |

EKS's cluster security group went with the cluster, and `platform.sh
destroy` finished in 114 s with nothing deleted by hand. It took longer than
B2 only because the node group outlasted the first run.

### Leftovers and spend

| Session | Leftover check | Estimated spend |
|---|---|---|
| A | [nothing left](results/m2-leftovers-2026-12-08T2306Z.md), after deleting three ENIs and a security group by hand | about $0.13 |
| B1 | [nothing left](results/m2-leftovers-2026-12-09T0125Z.md) | about $0.06 |
| B2 | [nothing left](results/m2-leftovers-2026-12-09T0348Z.md), after deleting a security group by hand | about $0.18 |
| B3 | [nothing left](results/m2-leftovers-2026-12-09T2031Z.md) | about $0.21 |

Credits: **$192.00** before session A, **$191.94** at 03:49 UTC on 9
December, when billing showed $0.06 of the about $0.37 estimated for A to
B2. At 19:03 UTC they read **$191.59** ($0.41 for A to B2), and the same
at 20:31 after B3; B3's about $0.21 had not reached billing yet. M2 in all:
about **$0.58** estimated.
