# Measurements

A dated log of what I measured on real AWS, with the commands I used. Only
numbers I measured go here, each with a link to its raw report in
[`results/`](results/). Spend comes from Cost Explorer (`UnblendedCost`,
record type `Usage`, filtered on the `Project` tag) and is dated when read,
because billing lags by hours. Failures are recorded with the rest.

Environment unless stated: one AWS account on the AWS Free plan, Region
eu-west-1, AWS CLI 2.39.0 with an `aws login` profile, from my laptop in
Lisbon.

## M0: Free plan checks, 8 December 2026

### Account facts (read-only, free)

`python scripts/freeplan_checks.py --save docs/results facts`, 11:27 UTC
([report](results/m0-freeplan-checks-2026-12-08.md)):

- Free plan active, **$192.05** of credits left, plan ends **25 April 2027
  15:59 UTC**.
- Free Tier eligible types: `t4g.micro` and `t4g.small` (arm64);
  `t3.micro`, `t3.small`, `t8i.micro`, `t8i.small`, `c7i-flex.large` and
  `m7i-flex.large` (x86_64). Without prefix delegation the VPC CNI allows
  4 pods on a `t4g.micro` (2 ENIs × 2 addresses) and 11 on a `t4g.small`
  (3 ENIs × 4), by the formula ENIs × (addresses − 1) + 2. M2 measures it.
- EKS: 1.37 (default), 1.36 and 1.35 in standard support; 1.37's ends on
  1 December 2027.
- Quotas: 32 vCPUs of Spot, 16 vCPUs of On-Demand standard instances.

### List prices used for the checks

AWS Price List API, eu-west-1, read on 8 December 2026:

| Item | Price |
|---|---|
| EKS cluster | $0.10 per hour |
| EKS Auto Mode management, `t4g.medium` (smallest Graviton size listed) | $0.00442 per hour |
| `t4g.micro`, `t4g.small` On-Demand | $0.0092, $0.0184 per hour |
| Public IPv4 address | $0.005 per hour |
| FIS action | $0.10 per action-minute |
| EKS Capabilities: Argo CD | $0.031622 per capability hour, $0.001568 per Application hour |

No Auto Mode management price is listed for `t4g.micro` or `t4g.small`.

### Billable checks

To be run.
