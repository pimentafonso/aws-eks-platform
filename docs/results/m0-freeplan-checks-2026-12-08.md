# Free plan checks

Raw output of `scripts/freeplan_checks.py`, eu-west-1, account on the AWS Free plan.

## Account facts (read-only)

Started 2026-12-08T11:27:22Z.

- Plan: FREE, ACTIVE.
- Credits remaining: 192.05 USD.
- Plan ends: 2027-04-25 15:59 UTC.

Free Tier eligible instance types in eu-west-1:

| Type | Architecture | vCPUs | Memory (MiB) | Max ENIs | IPv4 per ENI |
|---|---|---|---|---|---|
| c7i-flex.large | x86_64 | 2 | 4096 | 3 | 10 |
| m7i-flex.large | x86_64 | 2 | 8192 | 3 | 10 |
| t3.micro | x86_64 | 2 | 1024 | 2 | 2 |
| t3.small | x86_64 | 2 | 2048 | 3 | 4 |
| t4g.micro | arm64 | 2 | 1024 | 2 | 2 |
| t4g.small | arm64 | 2 | 2048 | 3 | 4 |
| t8i.micro | x86_64 | 2 | 1024 | 2 | 2 |
| t8i.small | x86_64 | 2 | 2048 | 3 | 4 |

EKS versions:

| Version | Status | Default | End of standard support |
|---|---|---|---|
| 1.37 | STANDARD_SUPPORT | True | 2027-12-01 00:00:00+00:00 |
| 1.36 | STANDARD_SUPPORT | False | 2027-08-02 01:00:00+01:00 |
| 1.35 | STANDARD_SUPPORT | False | 2027-03-27 00:00:00+00:00 |
| 1.34 | EXTENDED_SUPPORT | False | 2026-12-02 00:00:00+00:00 |
| 1.33 | EXTENDED_SUPPORT | False | 2026-07-29 01:00:00+01:00 |
| 1.32 | EXTENDED_SUPPORT | False | 2026-03-23 00:00:00+00:00 |

- Quota All Standard (A, C, D, H, I, M, R, T, Z) Spot Instance Requests: 32 vCPUs.
- Quota Running On-Demand Standard (A, C, D, H, I, M, R, T, Z) instances: 16 vCPUs.
- Default VPC subnets: 3, in 3 AZs.

## Launch a t4g.micro On-Demand instance

Started 2026-12-08T11:31:34Z.

- AMI: Amazon Linux 2023 arm64, `ami-015ec6c5e3411393b` (from `/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64`).
- **t4g.micro On-Demand instance: accepted.**
- `i-0ef77168731d4a900` reached `running` after 5 s.
- Terminated at once; `terminated` after 41 s, at 2026-12-08T11:32:24Z.

## Launch a t4g.small On-Demand instance

Started 2026-12-08T11:32:25Z.

- AMI: Amazon Linux 2023 arm64, `ami-015ec6c5e3411393b` (from `/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64`).
- **t4g.small On-Demand instance: accepted.**
- `i-08b54264319ca886d` reached `running` after 5 s.
- Terminated at once; `terminated` after 41 s, at 2026-12-08T11:33:15Z.

## Launch a t4g.small Spot instance

Started 2026-12-08T11:33:17Z.

- AMI: Amazon Linux 2023 arm64, `ami-015ec6c5e3411393b` (from `/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64`).
- **t4g.small Spot instance: accepted.**
- `i-086c88ffaede721b8` reached `running` after 6 s.
- Lifecycle: `spot`.
- Terminated at once; `terminated` after 41 s, at 2026-12-08T11:34:08Z.

## Launch a t4g.medium On-Demand instance

Started 2026-12-08T11:34:20Z.

- AMI: Amazon Linux 2023 arm64, `ami-015ec6c5e3411393b` (from `/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64`).
- **t4g.medium On-Demand instance: refused.** `InvalidParameterCombination`:

  > The specified instance type is not eligible for Free Tier. For a list of Free Tier instance types, run 'describe-instance-types' with the filter 'free-tier-eligible=true'.


## Fault Injection Service: one 1-minute wait action

Started 2026-12-08T11:34:26Z.

- **Create an experiment template: refused.** `SubscriptionRequiredException`:

  > The AWS Access Key Id needs a subscription for the service


## Create an EKS Auto Mode cluster, `eksp-check-auto`

Started 2026-12-08T11:34:48Z.

- **CreateCluster (EKS Auto Mode cluster): accepted.**
- `ACTIVE` after 626 s (requested 2026-12-08T11:35:04Z). Kubernetes 1.37, platform eks.9.

## Delete EKS cluster `eksp-check-auto`

Started 2026-12-08T11:52:37Z.

- `GONE` after 152 s, at 2026-12-08T11:55:11Z.

## Remove the checks' IAM roles

Started 2026-12-08T11:55:15Z.

- Deleted role `eksp-freeplan-cluster`.
- Deleted role `eksp-freeplan-fis`.
- Deleted role `eksp-freeplan-node`.

## Leftover check

Started 2026-12-08T11:55:23Z.


0 resource(s) left, checked at 2026-12-08T11:55:28Z.
