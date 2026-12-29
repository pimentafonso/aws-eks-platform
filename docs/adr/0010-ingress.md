# 0010. Ingress: a Terraform-owned ALB behind CloudFront, the controller binding pods to it

- **Status:** Proposed
- **Date:** 2026-12-19

## Context

The notes API needs to be reachable from the internet, the way the ECS
baseline is: CloudFront in front of an Application Load Balancer, the ALB
admitting only CloudFront. The baseline restricts the ALB in two ways: its
security group admits only CloudFront's origin-facing prefix list, and its
listener forwards only requests carrying a secret `X-Origin-Verify` header,
which CloudFront adds.

The AWS Load Balancer Controller can either **create** the ALB from an
`Ingress`, or **bind** pods to a target group that something else created,
through a `TargetGroupBinding`.

If the controller creates the ALB:

- Terraform does not know the ALB's DNS name when it creates CloudFront, so
  a deploy needs two applies, or CloudFront moves out of Terraform.
- The header rule would live in an Ingress annotation in a public
  repository, or be injected through Argo CD parameters.
- The controller needs the full reference policy: create and delete load
  balancers, target groups, listeners, rules and security groups, and
  change ingress rules on any security group it is pointed at.

If Terraform creates it:

- One apply creates the ALB, its listener and rule, the target group and
  CloudFront.
- The ALB carries `ExpiresAt` from Terraform's default tags, like
  everything else Terraform makes.
- The controller only registers and deregisters pod IPs.
- The controller's path that creates load balancers, and the reaper's path
  for load balancers held by a cluster, are not exercised on AWS. The
  reaper's tests cover the latter in moto.

The prefix list `com.amazonaws.global.cloudfront.origin-facing` has a weight
of 55 against the security group quota of 60 rules
([VPC managed prefix lists](https://docs.aws.amazon.com/vpc/latest/userguide/working-with-aws-managed-prefix-lists.html)),
so it needs a security group of its own.

## Decision

**Terraform owns the ALB.** A new `edge` module in the platform root
creates:

- An internet-facing ALB in the public subnets, with a security group that
  admits port 80 only from the CloudFront prefix list.
- A target group (`target_type = "ip"`, port 3000, health check
  `/ready`).
- An HTTP listener whose default action returns 403, and one rule that
  forwards to the target group when `X-Origin-Verify` matches.
- A rule on the cluster security group admitting port 3000 from the ALB's
  security group.
- A CloudFront distribution with the ALB as an HTTP origin (no domain, as
  in the baseline's dev environment), `PriceClass_100`, the managed
  `CachingDisabled`, `AllViewerExceptHostHeader` and `SecurityHeadersPolicy`
  policies, and the `X-Origin-Verify` custom header.

The header's value is a Terraform `random_password`. It lives in Terraform
state, which is encrypted in S3 and already holds secrets, and in the
listener rule and distribution. It is not in Secrets Manager and not in
git.

**The controller**, chart 3.8.0 (v3.8.0), installed by Argo CD:

- One replica, on a Karpenter node.
- `createIngressClassResource: false`, and the Service mutator webhook off:
  nothing in the cluster should ask it to create a load balancer.
- `--default-tags` set to `Project=aws-eks-platform`. The leftover check
  still looks for `elbv2.k8s.aws/cluster` tags.
- Pod Identity, with a role whose policy allows only reads and
  `RegisterTargets`/`DeregisterTargets` on target groups tagged
  `Project=aws-eks-platform`, under the boundary.
- `k8s/apps/notes-api` holds a `TargetGroupBinding` pointing at the target
  group ARN that the root chart passes in, with no `networking` block, so
  the controller never edits a security group.

**CloudFront and the reaper.** The reaper does not cover CloudFront. A
distribution has no hourly charge; without traffic, a forgotten one costs
nothing. Deleting one means disable, wait for it to deploy (several
minutes), then delete, which does not fit the reaper's runs. Instead:

- `platform.sh destroy` disables the distribution and waits
  (`aws cloudfront wait distribution-deployed`) before `terraform destroy`,
  and retries the delete once, as the baseline's `destroy.sh` does.
- The leftover check lists distributions tagged `Project`.
- A distribution left after the reaper has run is reported by the leftover
  check, and deleted by `destroy`.

## Consequences

- Two public IPv4 addresses for the ALB, $0.005 an hour each, on top of the
  ALB's own hour.
- The ALB never sees a viewer's IP: `trust proxy` 1 in the app takes the
  address from CloudFront's `X-Forwarded-For`.
- Viewer to CloudFront is HTTPS; CloudFront to the ALB is HTTP inside AWS's
  network, as in the baseline's dev environment.
- Destroy takes longer: the CloudFront disable and wait.
- If M4 or later wants controller-made load balancers, this decision and
  the controller's policy change together.

## How it held up

To be filled in after the M3 sessions.
