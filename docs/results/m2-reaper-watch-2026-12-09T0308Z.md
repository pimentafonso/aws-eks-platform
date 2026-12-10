# Reaper test: eksp-platform, expiry 09 December 2026, 03:08:54 UTC

`python scripts/leftovers.py watch`: the billable kinds (EKS cluster,
instances, volumes, Elastic IPs, load balancers), by the `Project` tag and
by the cluster's name, listed every minute. Each line is a change, with
the time and minutes:seconds after expiry.

```
02:22:08 (-46:45) EKS cluster eksp-platform (active)
02:22:08 (-46:45) Instance i-0492608cb3c0f62d2 (running, eksp-platform-nat)
02:22:08 (-46:45) Instance i-0e75e3160e8efa23c (running, eksp-platform-system)
02:22:08 (-46:45) Instance i-0751ae58f30a5ccb7 (running, ip-10-40-21-191.eu-west-1.compute.internal)
02:22:08 (-46:45) Instance i-04dcade76130ec584 (running, ip-10-40-16-117.eu-west-1.compute.internal)
02:22:08 (-46:45) Volume vol-069f286e6759d1ace (in-use)
02:22:08 (-46:45) Volume vol-0ed163eb7332e7b54 (in-use)
02:22:08 (-46:45) Volume vol-02510c95ed0ef1d85 (in-use)
02:22:08 (-46:45) Volume vol-089368511f95b692f (in-use)
03:11:02 (+2:08) Instance i-0492608cb3c0f62d2: gone
03:11:02 (+2:08) Volume vol-089368511f95b692f: gone
03:17:09 (+8:15) Instance i-0e75e3160e8efa23c: gone
03:17:09 (+8:15) Volume vol-0ed163eb7332e7b54: gone
03:19:11 (+10:17) EKS cluster eksp-platform (deleting)
03:23:16 (+14:22) EKS cluster eksp-platform: gone
03:26:19 (+17:25) Volume vol-02510c95ed0ef1d85: gone
03:26:19 (+17:25) Instance i-04dcade76130ec584: gone
03:26:19 (+17:25) Instance i-0751ae58f30a5ccb7: gone
03:26:19 (+17:25) Volume vol-069f286e6759d1ace: gone
```

**Nothing billable left at 03:26:19 UTC, +17:25 after expiry.**
