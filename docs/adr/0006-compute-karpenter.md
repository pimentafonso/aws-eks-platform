# 0006. Compute: self-managed Karpenter on `t4g.small`, Spot first, controller on a managed node group

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

The Free plan allows only `t4g.micro` and `t4g.small` among Graviton types,
and EKS Auto Mode cannot launch either
([ADR 0004](0004-free-plan-refusals.md)). Spot was accepted on `t4g.small`
in M0. So the nodes are `t4g.small` (2 vCPU, 2 GiB), launched by
self-managed Karpenter.

Three questions remain:

1. **Where Karpenter's own controller runs.** It cannot run on a node it
   launched: if that node went, nothing would replace it. The options are a
   managed node group or Fargate.
2. **Spot or On-Demand**, and what happens when Spot is taken back.
3. **How Karpenter gets permission to launch instances** inside the
   project's permissions boundary
   ([ADR 0003](0003-state-and-github-access.md)).

Prices, AWS Price List, eu-west-1, 8 December 2026:

| Item | Price |
|---|---|
| `t4g.small` On-Demand | $0.0184 an hour |
| `t4g.small` Spot (price history, 8 December, three AZs) | $0.0090 to $0.0101 an hour |
| Fargate | $0.04048 per vCPU-hour, $0.004445 per GB-hour; the smallest pod (0.25 vCPU, 0.5 GB) is about $0.0124 an hour |
| SQS standard | $0.40 per million requests; first million a month free |
| EventBridge rules for AWS service events | free |

**Managed node group or Fargate for the controller.** Fargate has not been
tested on this Free plan for EKS. It runs one pod per microVM, so the
controller's replicas and CoreDNS's would each be billed separately: two
Karpenter and two CoreDNS pods at the smallest size come to about $0.05 an
hour, against $0.0184 for one `t4g.small` that holds all of them, and
DaemonSets do not run on Fargate. A node group also exercises the reaper's
real delete path for node groups, which so far only moto has seen.

## Decision

**Controller.** A managed node group of **one On-Demand `t4g.small`**
(AL2023, arm64), labelled `eksp/role=system`. Karpenter's controller (one
replica, since there is one node) and CoreDNS run there. Karpenter's own
affinity keeps it off the nodes it launches. The node is tainted
`CriticalAddonsOnly`, so everything else goes to Karpenter's nodes. The node
group uses a launch template whose tag specifications put `Project` on its
instances, volumes and network interfaces: the node group's own tags, from
Terraform's `default_tags`, do not reach them. They carry no `ExpiresAt`:
it would change the launch template on every `extend` and roll the node,
so they take the cluster's through `eks:cluster-name`, as Karpenter's nodes
do.

**Nodes.** One `NodePool`, `general`:

- `node.kubernetes.io/instance-type In [t4g.small]` (a variable: on an
  account without the Free plan it would add `t4g.medium` and up),
  `kubernetes.io/arch In [arm64]`, `karpenter.sh/capacity-type In [spot,
  on-demand]`. Karpenter tries Spot first and falls back to On-Demand when
  Spot is not available.
- Consolidation `WhenEmptyOrUnderutilized` after one minute, and a CPU limit
  of 8 vCPUs (four nodes), well under the account's 16 On-Demand and 32 Spot
  vCPUs.
- Private subnets and the node security group, found by the
  `karpenter.sh/discovery` tag.

**`EC2NodeClass`**:

- AMI alias `al2023@latest`.
- `instanceProfile`, created by Terraform, **not** `role`. With `role`,
  Karpenter creates and deletes instance profiles itself and needs IAM write
  permissions; with a profile made by Terraform it needs only `iam:PassRole`
  on the node role.
- `tags: {Project: aws-eks-platform}`. Karpenter adds them to the instances,
  their volumes and network interfaces, and its launch templates, and adds
  `eks:eks-cluster-name` itself. No `ExpiresAt`: the node takes its
  cluster's ([ADR 0002](0002-session-only-platform-and-safety-net.md)).
- IMDSv2 only with a hop limit of 1, a 20 GB encrypted gp3 root volume.

**Interruption handling.** Karpenter's interruption queue: one SQS queue
and EventBridge rules for Spot interruption warnings, rebalance
recommendations, scheduled health events and instance state changes.
Karpenter long-polls the queue, about 180 requests an hour, inside SQS's
free million a month. With it, Karpenter drains a Spot node in the two
minutes before it is taken back. Without it, the pods die with the node.

**Permissions.** Karpenter's controller role comes through EKS Pod
Identity and carries the boundary. The boundary gets a statement for it:
launching instances and fleets and creating launch templates only with the
`Project` tag in the request, terminating instances and deleting launch
templates only with it on the resource, `iam:PassRole` on the node role
only, reading the queue, and reading public SSM parameters for AMI IDs.

**Versions.** Karpenter's latest release whose compatibility matrix lists
Kubernetes 1.37, pinned in Terraform.

## Consequences

- About $0.028 an hour of compute at rest: the system node ($0.0184) and one
  Spot node (about $0.0095). The system node is On-Demand so that the
  controller is not itself interrupted.
- One controller replica: if the system node fails, nodes are not launched
  or removed until the node group replaces it. Acceptable for a session-only
  platform, and part of what M4 measures.
- Karpenter launches through `CreateFleet`, which M0 did not test on the
  Free plan (M0 used `RunInstances`). The first Karpenter node in M2 is that
  test; a refusal goes in ADR 0004.
- M4's node-loss test uses `aws ec2 terminate-instances`, which sends no
  interruption warning. With the queue in place, a real Spot interruption
  would drain first; the write-up must not present the scripted test as the
  same thing.
- If an `EC2NodeClass` lost its `Project` tag, the nodes would be outside
  the reaper's permissions and listed in its email as *delete by hand*.

## How it held up

**M2, 8 and 9 December 2026**
([session A](../results/m2-session-a-2026-12-08.md),
[B1](../results/m2-session-b1-2026-12-09.md)):

- **Pending pod to Ready pod: 35 to 38 s**, in six runs, including three
  nodes at once. The `NodeClaim` is created in 3 to 5 s and the instance
  launched 2 to 3 s later; most of the rest is the node booting and
  joining (Ready at 33 to 36 s).
- **Spot every time**: 11 of 11 Karpenter nodes. The On-Demand fallback was
  never needed, so it is untested.
- **Consolidation** removed four empty nodes 2 min 4 s after their pods
  were deleted, with `consolidateAfter: 1m`.
- **The controller on the tainted system node** started in 9 s and ran on
  100m CPU and 256 MiB requested. Its only errors in normal running were
  `no subnets found` for its first 2 s.
- **Tags**: Karpenter's instances carried `Project` and
  `eks:eks-cluster-name`, so the reaper sees them as held by their cluster.
- **The permissions held**, with one gap that was not Karpenter's: the VPC
  CNI needed `ec2:ModifyNetworkInterfaceAttribute` on the instance as well
  as the ENI, to mark its secondary ENIs delete-on-termination (ADR 0008).

Not tested yet: a Spot interruption through the queue (M4), and the
On-Demand fallback.
