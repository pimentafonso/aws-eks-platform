# 0002. Session-only platform, with a reaper copied into this repository

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

A running platform costs roughly $0.22 an hour: the EKS control plane
($0.10), two or three `t4g.small` nodes ($0.0184 each), the ALB ($0.0252),
a `db.t4g.micro`, a NAT instance and public IPv4 addresses ($0.005 each).
These are rough figures from the AWS Price List on 8 December 2026; each
milestone's ADRs give exact ones. Left running, it would burn about $160
a month of credits. The account's Free plan ends on 25 April 2027 or when
the credits run out, and closes the account either way.

The network lab built a four-layer safety net (scripted destroy, `ExpiresAt`
tag, TTL reaper, budget) and tested it against real AWS twice. Moto missed
problems both times. Its reaper (`src/reaper/handler.py`) only acts on
resources whose `Project` tag is the lab's, set by an environment variable.

EKS adds resources Terraform does not create: load balancers made by the
Load Balancer Controller, instances and launch templates made by Karpenter,
and ENIs and security groups made by EKS and the VPC CNI. It also adds
resource types the lab's reaper does not know: EKS clusters with node
groups, RDS instances, and possibly ElastiCache.

## Decision

The same four layers, with the reaper as a **copy in this repository**, not
an extension of the lab's:

- The lab's repository is finished and I am not changing it. Extending its
  reaper would also tie this project's deletes to that project's release
  cycle and permissions boundary.
- The copy starts from the lab's handler at commit `d1a82dc`, credited in
  the file header, and adds the new kinds: EKS clusters (node groups and
  Fargate profiles first), RDS instances (no final snapshot), ElastiCache
  if used, and Karpenter instances and controller-made load balancers.
  Those two only carry the project's tags because Karpenter's
  `EC2NodeClass` and the controller's `--default-tags` are set to add them;
  the reaper also matches EKS's own `eks:eks-cluster-name` and
  `elbv2.k8s.aws/cluster` tags for this project's cluster names.
- It runs on the same schedule (every 15 minutes), has the same 10-hour
  hard cap, and can delete only resources carrying this project's tag,
  enforced in its role and in the permissions boundary.
- Two reapers in one account are independent, because each acts only on
  its own `Project` tag.

Added in M1, when the reaper was written:

- **Expiry inherited from the cluster.** Karpenter's `EC2NodeClass` and the
  controller's `--default-tags` live in `k8s/`, which Argo CD syncs from
  git, so they can carry `Project` but not a session's `ExpiresAt`. Under
  the lab's rule (no `ExpiresAt` means expired) every Karpenter node would
  be deleted within 15 minutes of launch. So a resource with no `ExpiresAt`
  of its own that names an `eksp*` cluster (`eks:eks-cluster-name`,
  `elbv2.k8s.aws/cluster` or `eks:cluster-name`) takes the cluster's
  `ExpiresAt`; once the cluster no longer exists, it has expired. The
  10-hour cap still counts from the resource's own creation time.
- **The cluster goes first, its nodes and load balancers after.** While
  the cluster is running, Karpenter and the controller would replace what
  the reaper deletes, so a cluster's resources wait (`held-by-cluster`)
  until it is deleting or gone. The cluster's node groups and Fargate
  profiles, which run those controllers, are deleted before the cluster.
- **No `Project` tag, no delete.** An `eksp*` cluster's instance or load
  balancer without the project tag (an `EC2NodeClass` that lost its tags,
  say) is outside the reaper's permissions. Once expired it is listed in
  the reaper's email as *delete by hand*, every run, until someone does.
  Widening the conditions to the cluster tags was rejected: anyone can
  name a cluster `eksp-something`.
- **RDS** instances are deleted with `SkipFinalSnapshot` and
  `DeleteAutomatedBackups`, so nothing is left billing for storage. The
  reaper cannot turn deletion protection off, so the platform keeps it off
  (M3); a protected instance shows up as an error in every email.
- **ElastiCache** is left out until ADR 0011 decides whether the platform
  uses it.
- **Every delete is conditioned on the tag.** The AWS Service
  Authorization Reference (read 8 December 2026) lists
  `aws:ResourceTag/${TagKey}` for `eks:DeleteCluster`,
  `eks:DeleteNodegroup`, `eks:DeleteFargateProfile` and
  `rds:DeleteDBInstance`, so no EKS or RDS delete needed an exception. The
  only unscoped EKS call is `eks:ListClusters`, which lists names; the
  reaper then reads each cluster's tags with `eks:DescribeCluster`.
- **Budget: $10 a month**, on the `Project` tag, before credits, emailing
  at 50% and 100% actual and 100% forecast. A platform costs about $0.22 an
  hour, so a month of sessions (M2 to M5, a few hours each) comes to about
  $3 to $5. One platform forgotten until the 10-hour cap adds about $2.20,
  which shows in the forecast. Spend past $10 in a month means the reaper
  failed more than once. $10 is about 5% of the $192 of credits left on
  8 December. Budgets without actions cost nothing (AWS Price List, 8
  December 2026: $0.00 per budget-day). The ECS baseline in M4 carries the
  HA platform's own tag, and its own budget.

## Consequences

- Two copies of similar code to maintain. Bugs found here are not fixed in
  the lab, and I note them for that repository instead.
- The reaper is trusted only after a real test: in M2 a cluster is deployed
  with a short expiry and no destroy, and the time from expiry to nothing
  billable is measured and published, as in the lab.
- Until M1 the reaper does not exist. The M0 Free plan checks run with every
  resource tagged and watched by hand, and end with a leftover check.
- The budget sees only tagged costs. Anything Kubernetes creates without
  the `Project` tag is invisible to it, as it is to the reaper; the
  leftover check after each session looks by cluster name as well.

## How it held up

**M1, 8 December 2026.** The account root applied in 30 s with no Free plan
refusal. The first scheduled run, 51 s later, read EC2, ELB, EKS and RDS
without an access error. An Elastic IP tagged with the project and left to
expire was released by the next scheduled run, 9 min 23 s after its expiry,
in one 3.8 s pass
([report](../results/m1-reaper-eip-2026-12-08.md)). The IAM policy simulator
allows every delete on resources with the project's tag and denies it on
another project's ([report](../results/m1-reaper-policy-2026-12-08.md)).

That shows the schedule, the read permissions and the simplest delete. The
new kinds (EKS clusters with node groups, Karpenter nodes held by their
cluster, controller load balancers, RDS) are tested only against moto so
far, and moto missed real problems in the lab twice. The test that counts
is M2's forgotten cluster.

**M2, 9 December 2026: a forgotten cluster**
([report](../results/m2-session-b2-2026-12-09.md),
[watch](../results/m2-reaper-watch-2026-12-09T0308Z.md)). A full platform
with two Spot Karpenter nodes was deployed with a 1-hour expiry and left
alone. The first scheduled run after expiry deleted the NAT instance, the
node group and then the cluster; the next run terminated the Karpenter
nodes once their cluster no longer existed. **Nothing billable was left
17 min 25 s after expiry**, with no errors and nothing the reaper lacked
permission for. The inherited expiry (a node takes its cluster's) and the
hold (a running cluster keeps its nodes) worked as designed on real AWS.

Two things it showed:

- **The hold lasted one run too long.** The first run spent 528 of its 600
  s waiting for the node group, deleted the cluster in its last pass, and
  ended with the Karpenter nodes still held. They ran 7 minutes past their
  control plane and kept EKS's cluster security group in use, so EKS left
  it behind and it blocked the VPC's deletion. It is free, and
  `platform.sh destroy` with the leftover check is what found it. The
  reaper now releases a cluster's held resources in the pass that deletes
  the cluster, with moto tests. **Retested on real AWS the same day**
  ([B3](../results/m2-session-b3-2026-12-09.md),
  [watch](../results/m2-reaper-watch-2026-12-09T2003Z.md)): the Karpenter
  nodes went in the same run as the cluster delete, EKS's security group
  went with the cluster, and the destroy needed no manual step.
- **A run can take most of its timeout** when a node group is slow to
  delete. If it ran out, the next run would carry on where it stopped, so
  a slow node group costs a run, not a miss. B3 is that case: the node
  group was still deleting at the timeout, the cluster went in the next
  run, and nothing billable was left at +25:05 instead of +17:25.
