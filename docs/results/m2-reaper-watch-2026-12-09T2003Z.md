# Reaper test: eksp-platform, expiry 09 December 2026, 20:03:46 UTC

`python scripts/leftovers.py watch`: the billable kinds (EKS cluster,
instances, volumes, Elastic IPs, load balancers), by the `Project` tag and
by the cluster's name, listed every minute. Each line is a change, with
the time and minutes:seconds after expiry.

```
19:17:14 (-46:31) EKS cluster eksp-platform (active)
19:17:14 (-46:31) Instance i-03317f523e56a7867 (running, ip-10-40-39-212.eu-west-1.compute.internal)
19:17:14 (-46:31) Instance i-0a6a1b76895664d1d (running, ip-10-40-25-92.eu-west-1.compute.internal)
19:17:14 (-46:31) Instance i-0ea942a7080a7a3be (running, eksp-platform-system)
19:17:14 (-46:31) Instance i-0aa1001a9ff71ad4d (running, eksp-platform-nat)
19:17:14 (-46:31) Volume vol-0da4a0ee54c6bfd8c (in-use)
19:17:14 (-46:31) Volume vol-0915b9e6c35e3b6ec (in-use)
19:17:14 (-46:31) Volume vol-002f4ebb3ace40f39 (in-use)
19:17:14 (-46:31) Volume vol-0d9de6f1b4cf131fd (in-use)
20:10:24 (+6:38) Instance i-0aa1001a9ff71ad4d (shutting-down, eksp-platform-nat)
20:11:25 (+7:39) Instance i-0aa1001a9ff71ad4d: gone
20:11:25 (+7:39) Volume vol-0915b9e6c35e3b6ec: gone
20:16:34 (+12:48) Instance i-0ea942a7080a7a3be (shutting-down, eksp-platform-system)
20:17:35 (+13:49) Instance i-0ea942a7080a7a3be: gone
20:17:35 (+13:49) Volume vol-002f4ebb3ace40f39: gone
20:25:47 (+22:01) EKS cluster eksp-platform (deleting)
20:25:47 (+22:01) Instance i-03317f523e56a7867 (shutting-down, ip-10-40-39-212.eu-west-1.compute.internal)
20:25:47 (+22:01) Instance i-0a6a1b76895664d1d (shutting-down, ip-10-40-25-92.eu-west-1.compute.internal)
20:25:47 (+22:01) Volume vol-0da4a0ee54c6bfd8c (available)
20:25:47 (+22:01) Volume vol-0d9de6f1b4cf131fd (available)
20:26:48 (+23:02) Instance i-0a6a1b76895664d1d: gone
20:26:48 (+23:02) Instance i-03317f523e56a7867: gone
20:26:48 (+23:02) Volume vol-0d9de6f1b4cf131fd: gone
20:26:48 (+23:02) Volume vol-0da4a0ee54c6bfd8c: gone
20:28:51 (+25:05) EKS cluster eksp-platform: gone
```

**Nothing billable left at 20:28:51 UTC, +25:05 after expiry.**
