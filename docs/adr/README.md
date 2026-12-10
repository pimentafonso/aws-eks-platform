# Architecture decision records

One decision per file: the context, what I chose, what it costs, and how it
held up once deployed. Records are written in the milestone that makes the
decision; a record that is later reversed stays, marked *Superseded*, with a
link to the one that replaced it. [0000](0000-template.md) is the template.

Prices are AWS list prices for eu-west-1, read from the AWS Price List on the
date each record gives.

| # | Decision | Milestone | Status |
|---|---|---|---|
| [0001](0001-terraform-roots-and-layout.md) | Terraform, with an always-on account root and a session-only platform root | M0 | Accepted |
| [0002](0002-session-only-platform-and-safety-net.md) | Session-only platform, with a reaper copied into this repository | M0 | Accepted |
| [0003](0003-state-and-github-access.md) | Terraform state, and a plan-only GitHub role | M0 | Accepted |
| [0004](0004-free-plan-refusals.md) | What the Free plan refused, and how the design changed | M0 | Accepted |
| [0005](0005-nat-instance.md) | One NAT instance for the platform's egress | M2 | Accepted |
| [0006](0006-compute-karpenter.md) | Compute: self-managed Karpenter on `t4g.small`, Spot first, controller on a managed node group | M2 | Accepted |
| [0007](0007-prefix-delegation.md) | Prefix delegation, with a measured pod cap per node | M2 | Accepted |
| [0008](0008-teardown-order.md) | Teardown order for the AWS resources Kubernetes creates | M2 | Accepted |
| 0009 | Self-hosted Argo CD or the EKS capability | M3 | to write |
| 0010 | Ingress: Load Balancer Controller, ALB and CloudFront | M3 | to write |
| 0011 | Data: RDS `db.t4g.micro`, and the cache | M3 | to write |
| 0012 | Secrets through the CSI driver and Pod Identity | M3 | to write |
| 0013 | Observability: cost first, then alarms | M3 | to write |
| 0014 | How the cluster is upgraded | M5 | to write |
| 0015 | Pod Security Admission or Kyverno | stretch | to write |
| 0016 | ECS or EKS: the recommendation | M6 | to write |
