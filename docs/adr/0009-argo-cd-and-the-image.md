# 0009. Delivery: self-hosted Argo CD on the system node, and the image in ECR

- **Status:** Proposed
- **Date:** 2026-12-19

## Context

M3 deploys the notes API, and from M3 on the cluster's workloads come from
`k8s/` through Argo CD ([ADR 0001](0001-terraform-roots-and-layout.md)).
Three questions:

1. **Which Argo CD.** EKS now offers Argo CD as a managed *capability*: AWS
   runs the controllers outside the cluster's nodes. Self-hosted Argo CD is
   one Helm release that runs on the cluster's own nodes.
2. **Where Argo CD runs.** From M3 the Karpenter `NodePool` is an Argo CD
   Application. If Argo CD runs on Karpenter's nodes, a fresh cluster
   deadlocks: Argo CD's pods wait for a node, and no node can be launched
   until Argo CD has synced the `NodePool`.
3. **Where the image lives,** and how the nodes pull it without stored
   credentials.

**The capability.** Its prerequisites say: "AWS Identity Center configured –
Required for Argo CD authentication (local users are not supported)"
([create-argocd-capability](https://docs.aws.amazon.com/eks/latest/userguide/create-argocd-capability.html)).
Turning on IAM Identity Center ends the Free plan
([ADR 0004](0004-free-plan-refusals.md)). The pricing page gives only a US
East example, $0.03 per capability-hour and $0.0015 per Application-hour
([EKS pricing](https://aws.amazon.com/eks/pricing/), read 19 December 2026);
no eu-west-1 figure is shown. With five Applications that is about $0.04 an
hour, against nothing for self-hosted pods on a node already paid for.

**Room on the system node.** [ADR 0004](0004-free-plan-refusals.md)
measured about 1,480m CPU and 969 MiB of memory free on the system node,
after Karpenter, CoreDNS and the DaemonSets.

## Decision

**Self-hosted Argo CD**, argo-cd Helm chart **10.20.12** (Argo CD v3.6.6),
installed by Terraform in the platform root:

- Trimmed to what a pull from a public repository needs: no Dex, no
  notifications controller, no ApplicationSet controller, one replica of
  the server, repo server, application controller and Redis. The UI is
  reached only with `kubectl port-forward`; the server is not exposed.
- **It runs on the system node.** Every Argo CD component tolerates
  `CriticalAddonsOnly` and selects `eksp/role=system`, with requests and
  limits set so that the total fits in the system node's measured
  headroom. If it does not fit, the fallback is a second On-Demand system
  node (+$0.0184 an hour), recorded here.
- It reads this public repository over HTTPS. It has no AWS permissions
  and no Pod Identity association.

**App of apps.** Terraform also installs `k8s/bootstrap`, a small chart
holding the root `Application`. Its values carry what a session knows only
at apply time: the Git revision, the instance profile and security group
for Karpenter, the target group ARN, the database and cache endpoints, the
image tag. It renders one child `Application` per directory under `k8s/`,
passing those values as Helm parameters. Nothing session-specific is
committed. The children:

| Application | Path | Sync wave |
|---|---|---|
| karpenter-nodes | `k8s/platform/karpenter-nodes` | 0 |
| aws-load-balancer-controller | upstream chart, values in `k8s/platform/aws-load-balancer-controller` | 1 |
| secrets-store-csi | upstream ASCP chart, which brings the CSI driver as a dependency | 1 |
| fluent-bit | `k8s/platform/fluent-bit` | 1 |
| notes-api | `k8s/apps/notes-api` | 2 |

Automated sync with self-heal and prune. The Karpenter controller stays in
Terraform: it launches the nodes everything else runs on.

**Teardown.** Self-heal would recreate the `NodePool` and Ingress objects
that `destroy` deletes ([ADR 0008](0008-teardown-order.md)). `destroy` gets
a new first step: scale `argocd-application-controller` to zero. The
`helm_release` for Argo CD and the root chart join the releases removed
from state when the cluster is already gone.

**The image.** An ECR repository `eksp-notes-api` in the **account root**,
which is always on, so the image survives between sessions:

- Tags are immutable; each image is tagged with the git commit it was
  built from. Scan on push. A lifecycle rule keeps the newest 5 images.
- CI pushes on `main` only, through a new GitHub OIDC role trusted for
  `repo:pimentafonso/aws-eks-platform:ref:refs/heads/main` and allowed only
  the ECR push actions on that repository. It is CI's first role that can
  write, so its trust is narrower than the plan role's.
- Before `main` has an image (during this PR), I push from my laptop with
  my own profile.
- Nodes pull with the node roles' existing `AmazonEC2ContainerRegistryPullOnly`
  policy: no pull secret, no stored credential.

GHCR was the alternative: no AWS role at all. It loses on the comparison
with the ECS baseline, which pulls from ECR; keeping the same registry
keeps pull times comparable.

## Consequences

- Argo CD costs memory on the one On-Demand node, not money, and the
  node's headroom becomes a limit to watch.
- Deploy time now includes Argo CD's sync. Measured from the end of
  `terraform apply` to every Application *Synced* and *Healthy*.
- A sync failure is no longer a Terraform error. `platform.sh deploy`
  waits for the Applications and fails with their status if they do not
  converge in 15 minutes.
- An ECR repository holding 5 images of about 60 MB costs under $0.01 a
  month.

## How it held up

To be filled in after the M3 sessions.
