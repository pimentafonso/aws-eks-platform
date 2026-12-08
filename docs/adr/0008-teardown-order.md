# 0008. Teardown order for the AWS resources Kubernetes creates

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

`terraform destroy` removes only what is in its state. A running cluster
creates AWS resources that Terraform never sees:

| Made by | Resources |
|---|---|
| Karpenter | instances, their volumes and network interfaces, launch templates |
| AWS Load Balancer Controller (M3) | load balancers, target groups, security groups |
| VPC CNI | secondary network interfaces on every node |
| EKS | the cluster security group, the control plane's network interfaces |

If the cluster goes first, nothing is left to clean them up. Karpenter's
nodes keep running and billing, and the load balancers keep billing. Their
network interfaces and security groups block the deletion of subnets and of
the VPC, so the destroy itself fails partway. In the network lab, a destroy
that left something behind was only noticed because the leftover check
looked for it.

The reaper ([ADR 0002](0002-session-only-platform-and-safety-net.md)) is the
safety net for a forgotten platform. It deletes billable resources only,
and it waits for the cluster to start deleting. A deliberate destroy should
not rely on it.

## Decision

`scripts/platform.sh destroy` runs these steps in order, and stops at the
first that fails:

1. **Load balancers.** Delete every Service of type `LoadBalancer` and every
   Ingress in all namespaces, then wait until no load balancer tagged with
   the cluster (`elbv2.k8s.aws/cluster`) is left. The controller deletes
   them while it is still running. There are none in M2; the step is there
   for M3.
2. **Karpenter's nodes.** Delete every `NodePool`, then wait until no
   `NodeClaim` is left and no instance tagged with the cluster
   (`eks:eks-cluster-name`) is running. Karpenter drains and terminates its
   nodes while it is still running.
3. **`terraform destroy`.** The Helm releases go first (they depend on the
   cluster), then the node group, add-ons, cluster, IAM and network.
4. **Leftover check** (`platform.sh leftovers`, `scripts/leftovers.py`),
   which looks both by the `Project` tag and by the cluster's name or tags,
   because Kubernetes-made resources may carry one and not the other:
   - instances, volumes, Elastic IPs, network interfaces
   - launch templates
   - load balancers and target groups
   - security groups
   - the EKS cluster
   - `/aws/eks/<cluster>` log groups
   - instance profiles and the interruption queue

   It writes a report to `docs/results/` and exits non-zero if anything is
   left.

`destroy` times each step, so the measurements include the drain.

If the cluster is already gone (the reaper got there first, say), steps 1
and 2 are skipped with a message, Terraform destroys what is left, and the
leftover check runs as usual. It then finds whatever the reaper does not
delete because it is free (launch templates, security groups, network
interfaces), and those are deleted by hand and recorded.

## Consequences

- A destroy takes longer than `terraform destroy` alone: Karpenter's drain
  waits for pods to leave and instances to terminate.
- The check reads a few more services than the reaper, and can be run on
  its own at any time.
- Anything a controller made without our tags and without its cluster's
  tags would still be missed; each controller is configured to add both
  (ADR 0006 for Karpenter, ADR 0010 for the Load Balancer Controller).

## How it held up

To be filled in after M2.
