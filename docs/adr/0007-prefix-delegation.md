# 0007. Prefix delegation, with a measured pod cap per node

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

The Amazon VPC CNI gives every pod an address from the VPC. Without prefix
delegation each address takes a slot on one of the node's network
interfaces, so the pod count is capped by the instance type:
ENIs × (addresses per ENI − 1) + 2. A `t4g.small` has 3 ENIs with 4
addresses each, so **11 pods**. Three of them go to DaemonSets on every node
(`aws-node`, `kube-proxy`, `eks-pod-identity-agent`), leaving 8 for
everything else.

With prefix delegation the CNI assigns /28 prefixes (16 addresses) instead
of single addresses. The same formula gives 3 × 3 × 16 + 2 = 146, and AWS's
max-pods calculator caps instances under 30 vCPUs at **110**.

That cap is not free on a 2 GiB node. On AL2023 the kubelet's memory
reservation grows with the pod cap: 255 MiB + 11 MiB × max pods. At 11 pods
that is 376 MiB; at 110 it is 1,465 MiB, about three quarters of the node,
which leaves room for almost no pods by memory, however many addresses
there are. CPU reservations do not depend on the pod count.

Karpenter does not know whether prefix delegation is on. It works out a
node's pod cap from the ENI formula unless `kubelet.maxPods` is set in the
`EC2NodeClass`, and it plans its bin-packing on that figure.

## Decision

Measure, then choose. In the M2 session, for each setting, I record the
`t4g.small` node's pod capacity, its allocatable memory and CPU, and how
many small pods (the `pause` image, 10m CPU and 16 MiB requests) actually
reach `Running` before the rest stay `Pending`:

| Setting | VPC CNI | `kubelet.maxPods` |
|---|---|---|
| A | `ENABLE_PREFIX_DELEGATION=false` | unset (Karpenter computes 11) |
| B | `ENABLE_PREFIX_DELEGATION=true` | 110 |
| C | `ENABLE_PREFIX_DELEGATION=true` | a cap chosen from A and B, about 30 |

The expected outcome is **C**: prefix delegation on, with the cap set where
the kubelet's reservation still leaves memory for the app. Whatever the
measurement shows is what ships, and the cap is a variable
(`node_max_pods`).

Other settings that go with it:

- `WARM_PREFIX_TARGET=1`, so a node holds one spare prefix rather than a
  spare ENI's worth.
- The private subnets are /20s (4,096 addresses each), so there is room for
  contiguous /28 prefixes; a fragmented subnet is the usual reason prefix
  delegation fails to assign one.
- The managed node group for the system node gets the same cap through its
  launch template's `nodeadm` configuration, so both kinds of node behave
  the same.

## Consequences

- The app's capacity per node is set by memory, not by IP addresses, once
  prefix delegation is on. The pod count alone overstates what a
  `t4g.small` can hold, so ADR 0004's *How it held up* records the
  allocatable memory too.
- Each node takes at least one /28 from its subnet, even with one pod.
- Changing prefix delegation affects new nodes only; the measurement
  replaces the Karpenter node between settings.

## How it held up

**Measured 8 and 9 December 2026**
([session A](../results/m2-session-a-2026-12-08.md),
[B1](../results/m2-session-b1-2026-12-09.md)): one fresh Spot `t4g.small`
per setting, 16 small pods pinned to it.

| Setting | Allocatable memory | Pods on the node | What stopped more |
|---|---|---|---|
| A: off, `maxPods` 11 | 1,397,576 Ki | 9 at 240 s (session A); 11 (B1) | the pod cap; filling it was slow |
| B: on, 110 | 1,397,576 Ki | **51** | memory |
| C: on, 30 | 1,397,576 Ki | **30** | the pod cap |

**The premise in the context was wrong for these nodes.** The kubelet's
memory reservation did not grow with `maxPods`: it was 476 MiB at 11, 30
and 110 (255 + 11 × 11 = 376 MiB, plus a 100 MiB eviction threshold). It
is worked out from the ENI formula's 11 pods, whatever `maxPods` says. So a
high cap costs no memory; it only lets a node accept more pods than its
memory can hold, which B shows.

**C ships**, as planned, for a different reason than the one given: 30 is
above what the app needs (memory, not addresses, binds first, ADR 0004),
and below the point where a node would accept pods it cannot run. Setting
A works, but each extra ENI is a create and an attach, and pods that miss
an address back off and wait.

Moving the CNI from on to off left `WARM_PREFIX_TARGET=1` in the
`aws-node` environment, where it does nothing. The add-on's configuration
is replaced as a whole only on a fresh cluster.
