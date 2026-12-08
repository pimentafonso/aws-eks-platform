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
