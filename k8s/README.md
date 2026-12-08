# k8s

What Argo CD syncs into the cluster from this repository, from M2: the
platform components (Karpenter node pools, the AWS Load Balancer Controller)
and the notes API. Terraform creates the AWS side and installs Argo CD; see
[ADR 0001](../docs/adr/0001-terraform-roots-and-layout.md).
