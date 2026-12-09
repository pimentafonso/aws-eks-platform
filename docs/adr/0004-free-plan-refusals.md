# 0004. What the Free plan refused, and how the design changed

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

The account stays on the AWS Free plan. My HA platform found its limits one
failed deploy at a time (GuardDuty, `t4g.nano`, `db.t4g.small`, more than
one day of RDS backups, RDS Proxy, IAM Identity Center), and each refusal
in a data stack cost an 11-minute create and rollback. This time I tested
first, with the smallest test for each question, on 8 December 2026
([measurements](../measurements.md#m0-free-plan-checks-8-december-2026)).

| Question | Answer |
|---|---|
| Create an EKS cluster? | Yes |
| Create an EKS Auto Mode cluster? | Yes, but it cannot launch a node: `t4g.small` is not among its types (`NoCompatibleInstanceTypes`) and `t4g.medium` is not Free Tier eligible (`FreeTierIneligible`) |
| Which Graviton types? | `t4g.micro` and `t4g.small` only; `t4g.medium` refused (`InvalidParameterCombination`) |
| Spot? | Yes, on `t4g.small` |
| FIS? | No: `SubscriptionRequiredException` when creating a template |
| Managed Argo CD (EKS capability)? | Not tested: AWS's documentation requires IAM Identity Center, which would take the account off the Free plan |

## Decision

The target architecture stays, with these changes. Each is a deploy-time
setting where it can be, as in the HA platform, so the design for an
account without these limits is still in the code:

1. **Karpenter, self-managed, not Auto Mode.** Auto Mode is accepted at the
   cluster level but cannot run a single node on any Free Tier type. The
   full compute choice (where Karpenter's own controller runs, the node
   pools) is ADR 0006.
2. **Nodes are `t4g.small` (2 vCPU, 2 GiB).** `t4g.micro` has 1 GiB and
   allows 4 pods without prefix delegation, too small for the platform's
   own components. The node pools' instance list is a variable; on an
   account without the Free plan it would add `t4g.medium` and larger.
3. **Spot is used**, with On-Demand as the fallback, because the account
   allows it. Losing a Spot node is the M4 test.
4. **Node loss is simulated with `aws ec2 terminate-instances`,** because
   FIS is refused. That is what a Spot interruption does to a node in the
   end, but without the two-minute warning; ADR 0006 records what the
   warning would add.
5. **Argo CD is self-hosted**, installed by Terraform with Helm (ADR 0009).
6. **RDS is single-AZ `db.t4g.micro` with 1 day of backups,** the class and
   retention the HA platform's Free plan overrides used. RDS Proxy is not
   used: the Free plan refused it there.

## Consequences

- Node capacity is small. Two `t4g.small` nodes have 4 vCPUs and 4 GiB
  between them, before the kubelet's reservations. The platform's own pods
  (Karpenter, the Load Balancer Controller, Argo CD, CoreDNS, the CSI
  driver, the observability agent) compete with the app for it, and the
  cost per useful vCPU is worse than on larger nodes. The comparison has to
  say so: ECS Fargate charges nothing for its control plane's components.
- Auto Mode, the option with the least operational effort, cannot be
  measured. The recommendation in ADR 0016 can only describe it.
- FIS's EKS actions (pod and node faults with stop conditions) cannot be
  shown; the failure tests are scripted instead.

## How it held up

**M2, 8 and 9 December 2026.** Every change held on real AWS
([session A](../results/m2-session-a-2026-12-08.md),
[B1](../results/m2-session-b1-2026-12-09.md)):

- Karpenter launched every node through `CreateFleet`, which M0 had not
  tested; the Free plan accepted it.
- Spot was granted for all 11 Karpenter nodes across the three sessions,
  in eu-west-1a and 1b.
- A `t4g.small` has 1,885,000 Ki of memory and 2 vCPUs; the kubelet leaves
  **1,365 MiB and 1,930m allocatable**, whatever the pod cap (ADR 0007).

Headroom on 9 December, with nothing of the app's deployed:

| Node | Requested | Left for M3 |
|---|---|---|
| Karpenter node (`maxPods` 30) | 150m CPU, 0 memory (three DaemonSets) | about 1,780m, 1,365 MiB, 26 pods |
| System node (tainted) | 450m CPU, 396 MiB (DaemonSets, Karpenter, two CoreDNS) | about 1,480m, 969 MiB |

So one Karpenter node holds about 1.3 GiB of requests. M3 adds the Load
Balancer Controller, Argo CD and the app; Argo CD alone asks for several
hundred MiB, which is why the comparison counts nodes, not pods.
