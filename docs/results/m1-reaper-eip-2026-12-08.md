# M1: the reaper releases an expired Elastic IP, 8 December 2026

The small real test of the deployed reaper (`eksp-reaper`, scheduled every
15 minutes). The full test, a forgotten cluster, is M2's.

## What I did

At 17:55:59 UTC I allocated one Elastic IP, not associated with anything,
with the tags `Project=aws-eks-platform`, `Name=eksp-reaper-test` and
`ExpiresAt=2026-12-08T18:00:59Z` (5 minutes ahead), then left it. A loop on my
laptop ran `aws ec2 describe-addresses` on the `Name` tag every 20 s until the
address was gone.

## The reaper's CloudWatch log (`/aws/lambda/eksp-reaper`)

The first scheduled run, 51 s after the apply, before the address existed:

```
17:55:47.228 START RequestId: 9a6b1844-7a8e-43a8-aff0-507c895c5c00 Version: $LATEST
17:55:50.055 [INFO] {"deleted": [], "remaining": [], "not_ours": [], "errors": {}, "passes": 1, "dry_run": false}
17:55:50.082 REPORT Duration: 2853.82 ms Billed Duration: 3138 ms Memory Size: 256 MB Max Memory Used: 115 MB Init Duration: 283.92 ms
```

The next scheduled run:

```
18:10:18.153 START RequestId: 9a6b1847-fe8e-43a8-aff0-507c895c5c00 Version: $LATEST
18:10:21.656 [INFO] {"deleted": [{"kind": "elastic-ip", "id": "eipalloc-0d50b46b3e4b0d51c", "reason": "expired at 2026-12-08T18:00:59Z"}], "remaining": [], "not_ours": [], "errors": {}, "passes": 1, "dry_run": false}
18:10:21.915 REPORT Duration: 3760.91 ms Billed Duration: 4098 ms Memory Size: 256 MB Max Memory Used: 116 MB Init Duration: 336.94 ms
```

(Timestamps UTC; the log lines' own request IDs and timestamp prefixes are
trimmed.)

## Result

| | Time (UTC) |
|---|---|
| allocated | 17:55:59 |
| `ExpiresAt` | 18:00:59 |
| reaper run starts | 18:10:18.2 |
| address released (the run's summary line) | 18:10:21.7 |
| my loop sees it gone | 18:10:38 |

**9 min 23 s from expiry to deletion**: 9 min 19 s waiting for the schedule
and 3.5 s in the run, one pass, no errors. The address existed for 14.4
minutes in all, about $0.0012 at $0.005 an hour.

A run with nothing to delete took 2.9 s; this one 3.8 s. Both runs read EC2,
ELB, EKS and RDS with no access error, so every describe and list call the
reaper makes is allowed by its role and the boundary. The SNS summary email
was published (the run deleted something); the subscription was still
waiting for confirmation, so it was not delivered.
