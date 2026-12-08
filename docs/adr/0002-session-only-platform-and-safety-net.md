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

## Consequences

- Two copies of similar code to maintain. Bugs found here are not fixed in
  the lab, and I note them for that repository instead.
- The reaper is trusted only after a real test: in M2 a cluster is deployed
  with a short expiry and no destroy, and the time from expiry to nothing
  billable is measured and published, as in the lab.
- Until M1 the reaper does not exist. The M0 Free plan checks run with every
  resource tagged and watched by hand, and end with a leftover check.

## How it held up

To be filled in after the M2 reaper test.
