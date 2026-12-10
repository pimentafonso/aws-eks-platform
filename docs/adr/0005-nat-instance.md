# 0005. One NAT instance for the platform's egress

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

The nodes run in private subnets. They need outbound IPv4 to reach the EKS
API endpoint, pull images (`public.ecr.aws` for Karpenter, ECR for the app),
fetch the EKS-optimised AMI's packages and, from M3, reach Secrets Manager.
The platform lives for a few hours per session and carries only test
traffic.

The options, at AWS list prices for eu-west-1 read on 8 December 2026:

| Option | Per hour | Per GB processed | Notes |
|---|---|---|---|
| NAT Gateway, one AZ | $0.048 + $0.005 for its public IPv4 = **$0.053** | $0.048 | managed, scales, heals itself; one per AZ for AZ independence |
| NAT Gateway, one per AZ | $0.106 | $0.048 | what a production platform would use |
| NAT instance, `t4g.micro` | $0.0092 + $0.005 for its public IPv4 = **$0.0142** | none | one instance, no failover, I patch it |
| Interface endpoints instead (ECR API, ECR DKR, STS, EKS, EC2, SSM...) | about $0.011 per endpoint per AZ | $0.01 | needs six or more; `public.ecr.aws` still needs a NAT |

[aws-ha-web-platform](https://github.com/pimentafonso/aws-ha-web-platform)
made the same choice for its dev environment (its ADR 0004): a NAT instance
on Amazon Linux 2023 with one iptables `MASQUERADE` rule, managed NAT
Gateways in prod. It planned a `t4g.nano` and the Free plan refused it, so it
runs a `t4g.micro`. The network lab later ran the same instance as one of
its two egress modes and measured it against a NAT Gateway.

The NAT Gateway is about $0.039 an hour dearer, before data: about a quarter
of a running M2 platform's $0.15 an hour.

## Decision

One NAT instance, the same as the HA platform's dev one, in the first public
subnet:

- `t4g.micro`, Amazon Linux 2023 (arm64) from the public SSM parameter,
  `source_dest_check` off, user data that enables forwarding and adds a
  `MASQUERADE` rule for the VPC range.
- An auto-assigned public IPv4 address, not an Elastic IP: it goes with the
  instance, so a forgotten platform cannot leave an address billing on its
  own.
- IMDSv2 only, no SSH key and no inbound rule but the VPC range, an
  encrypted 8 GB gp3 root volume, and no instance profile: it calls no AWS
  API. If I need a shell on it, SSM is added then, with a role inside the
  boundary.
- Both private subnets' route tables send `0.0.0.0/0` to its network
  interface.

## Consequences

- The platform saves about $0.039 an hour, and pays nothing per GB for the
  images every new node pulls.
- **One AZ for egress.** If the NAT's AZ fails, nodes in the other AZ lose
  outbound access as well. M4's "lose an AZ" test cordons and drains the
  nodes of one AZ; it does not take the AZ's network away, so it does not
  exercise this. The comparison with ECS has to say so: the HA platform's
  dev environment has the same single NAT, its prod has two NAT Gateways.
- It does not heal itself. If the instance stops, private subnets lose
  outbound access until it is replaced. For a session-only platform the fix
  is the next apply.
- The ECS baseline in M4 runs the HA platform's dev environment, so both
  sides have the same kind of egress.
- On an account without the Free plan and for production, the answer is a
  NAT Gateway per AZ; the module keeps that as a variable (`egress`), the
  same switch as the lab's.

## How it held up

**M2, 8 and 9 December 2026.** The `t4g.micro` NAT instance started in 14 s
and gave the private subnets everything they needed: nodes joined, images
came from ECR and `public.ecr.aws`, and Karpenter, the VPC CNI and the Pod
Identity agent reached AWS's APIs. Nothing in M2 needed a NAT Gateway's
throughput. It is destroyed in about 30 s.

The one fault was in the teardown, not the data path: the first destroy
removed the public route while Karpenter still needed egress to finish
uninstalling (ADR 0008). Throughput under the app's load is M3's to
measure.
