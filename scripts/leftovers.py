"""Leftover check after a platform destroy (docs/adr/0008).

Looks for everything a platform session can leave behind, billable or not,
both by the Project tag and by the cluster's name or the tags Kubernetes
controllers put on what they make, because a controller-made resource may
carry one and not the other:

    the EKS cluster, instances, volumes, Elastic IPs, network interfaces,
    launch templates, load balancers, target groups, security groups, VPCs,
    /aws/eks log groups, instance profiles and IAM roles, the interruption
    queue and its EventBridge rules

and the billable kinds the reaper knows, read the reaper's way. The account
root (infra/account) also carries the Project tag; none of its resources is
of a kind checked here, except its IAM roles, which are told apart by name.

    python scripts/leftovers.py check [--cluster eksp-platform] [--save docs/results]
        exit 1 if anything is left
    python scripts/leftovers.py wait-nodes [--cluster ...]
        wait until none of Karpenter's instances is running (after its drain)
    python scripts/leftovers.py wait-load-balancers [--cluster ...]
        wait until the Load Balancer Controller's load balancers are gone
    python scripts/leftovers.py watch --expires <ISO time> [--interval 60] [--save docs/results]
        list the billable kinds every minute and log each change, until none
        is left: how long the reaper takes with a forgotten cluster
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "reaper"))
import handler as reaper

PROJECT = "aws-eks-platform"
GONE_STATES = {"terminated", "deleted", "deleting"}


def _tags(items: list[dict] | None) -> dict[str, str]:
    return {t["Key"]: t["Value"] for t in items or []}


def _pages(client: Any, operation: str, key: str, **kwargs: Any) -> Iterator[dict]:
    for page in client.get_paginator(operation).paginate(**kwargs):
        yield from page.get(key, [])


def _cluster_tagged(tags: dict[str, str], cluster: str) -> bool:
    """Whether a resource's tags tie it to the cluster, as EKS, Karpenter,
    the VPC CNI or the Load Balancer Controller set them."""
    return (
        tags.get("Project") == PROJECT
        or tags.get(f"kubernetes.io/cluster/{cluster}") in ("owned", "shared")
        or cluster
        in (
            tags.get("eks:eks-cluster-name"),
            tags.get("eks:cluster-name"),
            tags.get("aws:eks:cluster-name"),
            tags.get("elbv2.k8s.aws/cluster"),
            tags.get("karpenter.k8s.aws/cluster"),
            tags.get("cluster.k8s.amazonaws.com/name"),
            tags.get("karpenter.sh/discovery"),
        )
    )


class Checker:
    def __init__(self, cluster: str, session: Any = None) -> None:
        s = session or boto3.Session()
        self.cluster = cluster
        self.ec2 = s.client("ec2")
        self.elbv2 = s.client("elbv2")
        self.eks = s.client("eks")
        self.logs = s.client("logs")
        self.iam = s.client("iam")
        self.sqs = s.client("sqs")
        self.events = s.client("events")

    # Each check returns "id (detail)" strings for what is still there.

    def clusters(self) -> list[str]:
        found = []
        for name in _pages(self.eks, "list_clusters", "clusters"):
            if name == self.cluster or name.startswith(reaper.PREFIX):
                status = self.eks.describe_cluster(name=name)["cluster"]["status"]
                found.append(f"{name} ({status.lower()})")
        return found

    def instances(self) -> list[str]:
        found = []
        for r in _pages(self.ec2, "describe_instances", "Reservations"):
            for i in r["Instances"]:
                tags = _tags(i.get("Tags"))
                state = i["State"]["Name"]
                if state not in GONE_STATES and _cluster_tagged(tags, self.cluster):
                    found.append(f"{i['InstanceId']} ({state}, {tags.get('Name', '')})")
        return found

    def karpenter_nodes(self) -> list[str]:
        """Instances Karpenter launched for this cluster, still running."""
        return [i for i in self.instances() if i.split(" ", 1)[0] in self._karpenter_instance_ids()]

    def _karpenter_instance_ids(self) -> set[str]:
        filters = [
            {"Name": "tag:eks:eks-cluster-name", "Values": [self.cluster]},
            {"Name": "tag-key", "Values": ["karpenter.sh/nodepool"]},
        ]
        return {
            i["InstanceId"]
            for r in _pages(self.ec2, "describe_instances", "Reservations", Filters=filters)
            for i in r["Instances"]
        }

    def controller_load_balancers(self) -> list[str]:
        """Load balancers the AWS Load Balancer Controller made for this cluster."""
        arns = [
            lb["LoadBalancerArn"]
            for lb in _pages(self.elbv2, "describe_load_balancers", "LoadBalancers")
        ]
        return [
            arn
            for arn, tags in self._elb_tagged(arns).items()
            if tags.get("elbv2.k8s.aws/cluster") == self.cluster
        ]

    def volumes(self) -> list[str]:
        return [
            f"{v['VolumeId']} ({v['State']})"
            for v in _pages(self.ec2, "describe_volumes", "Volumes")
            if _cluster_tagged(_tags(v.get("Tags")), self.cluster)
        ]

    def elastic_ips(self) -> list[str]:
        return [
            f"{a['AllocationId']} ({a.get('PublicIp')})"
            for a in self.ec2.describe_addresses()["Addresses"]
            if _cluster_tagged(_tags(a.get("Tags")), self.cluster)
        ]

    def network_interfaces(self) -> list[str]:
        vpcs = set(self._vpc_ids())
        found = []
        for n in _pages(self.ec2, "describe_network_interfaces", "NetworkInterfaces"):
            tags = _tags(n.get("TagSet"))
            if (
                _cluster_tagged(tags, self.cluster)
                or n.get("VpcId") in vpcs
                or self.cluster in (n.get("Description") or "")
            ):
                detail = f"{n['Status']}, {n.get('Description', '')}"
                found.append(f"{n['NetworkInterfaceId']} ({detail})")
        return found

    def launch_templates(self) -> list[str]:
        return [
            f"{t['LaunchTemplateId']} ({t['LaunchTemplateName']})"
            for t in _pages(self.ec2, "describe_launch_templates", "LaunchTemplates")
            if _cluster_tagged(_tags(t.get("Tags")), self.cluster)
            or t["LaunchTemplateName"].startswith(self.cluster)
        ]

    def _elb_tagged(self, arns: list[str]) -> dict[str, dict[str, str]]:
        out = {}
        for i in range(0, len(arns), 20):
            for d in self.elbv2.describe_tags(ResourceArns=arns[i : i + 20])["TagDescriptions"]:
                out[d["ResourceArn"]] = _tags(d.get("Tags"))
        return out

    def load_balancers(self) -> list[str]:
        arns = [
            lb["LoadBalancerArn"]
            for lb in _pages(self.elbv2, "describe_load_balancers", "LoadBalancers")
        ]
        return [
            arn
            for arn, tags in self._elb_tagged(arns).items()
            if _cluster_tagged(tags, self.cluster)
        ]

    def target_groups(self) -> list[str]:
        arns = [
            tg["TargetGroupArn"]
            for tg in _pages(self.elbv2, "describe_target_groups", "TargetGroups")
        ]
        return [
            arn
            for arn, tags in self._elb_tagged(arns).items()
            if _cluster_tagged(tags, self.cluster)
        ]

    def security_groups(self) -> list[str]:
        vpcs = set(self._vpc_ids())
        return [
            f"{g['GroupId']} ({g['GroupName']})"
            for g in _pages(self.ec2, "describe_security_groups", "SecurityGroups")
            if _cluster_tagged(_tags(g.get("Tags")), self.cluster)
            or g["VpcId"] in vpcs
            or g["GroupName"].startswith(self.cluster)
            or g["GroupName"].startswith(f"eks-cluster-sg-{self.cluster}")
        ]

    def _vpc_ids(self) -> list[str]:
        return [
            v["VpcId"]
            for v in _pages(self.ec2, "describe_vpcs", "Vpcs")
            if _cluster_tagged(_tags(v.get("Tags")), self.cluster)
            or _tags(v.get("Tags")).get("Name") == self.cluster
        ]

    def vpcs(self) -> list[str]:
        return self._vpc_ids()

    def log_groups(self) -> list[str]:
        return [
            g["logGroupName"]
            for g in _pages(
                self.logs, "describe_log_groups", "logGroups", logGroupNamePrefix="/aws/eks/"
            )
            if g["logGroupName"].startswith(f"/aws/eks/{self.cluster}/")
            or g["logGroupName"].startswith(f"/aws/eks/{reaper.PREFIX}")
        ]

    def instance_profiles(self) -> list[str]:
        return [
            p["InstanceProfileName"]
            for p in _pages(self.iam, "list_instance_profiles", "InstanceProfiles")
            # Terraform's, and any Karpenter made itself (<cluster>_<hash>).
            if p["InstanceProfileName"].startswith(self.cluster)
        ]

    def iam_roles(self) -> list[str]:
        return [
            r["RoleName"]
            for r in _pages(self.iam, "list_roles", "Roles")
            if r["RoleName"].startswith(f"{self.cluster}-")
        ]

    def queues(self) -> list[str]:
        urls = self.sqs.list_queues(QueueNamePrefix=self.cluster).get("QueueUrls", [])
        return [u.rsplit("/", 1)[-1] for u in urls]

    def event_rules(self) -> list[str]:
        return [
            r["Name"] for r in _pages(self.events, "list_rules", "Rules", NamePrefix=self.cluster)
        ]

    def billable(self) -> list[str]:
        """What the reaper sees, read its way (each kind from its own service)."""
        clients = reaper.Clients.default()
        return [f"{kind.name} {r.id} ({r.state})" for kind, r in reaper.look(clients).resources]

    CHECKS: ClassVar[list[tuple[str, str]]] = [
        ("EKS clusters", "clusters"),
        ("Billable, as the reaper sees them", "billable"),
        ("Instances", "instances"),
        ("Volumes", "volumes"),
        ("Elastic IPs", "elastic_ips"),
        ("Load balancers", "load_balancers"),
        ("Target groups", "target_groups"),
        ("Network interfaces", "network_interfaces"),
        ("Launch templates", "launch_templates"),
        ("Security groups", "security_groups"),
        ("VPCs", "vpcs"),
        ("/aws/eks log groups", "log_groups"),
        ("Instance profiles", "instance_profiles"),
        ("IAM roles", "iam_roles"),
        ("SQS queues", "queues"),
        ("EventBridge rules", "event_rules"),
    ]

    def run(self) -> list[tuple[str, list[str]]]:
        return [(title, getattr(self, method)()) for title, method in self.CHECKS]


def report(cluster: str, results: list[tuple[str, list[str]]], when: datetime) -> str:
    left = sum(len(items) for _, items in results)
    lines = [
        f"# Leftover check: {cluster}, {when:%d %B %Y, %H:%M:%S} UTC",
        "",
        "`python scripts/leftovers.py check`, looking by the `Project` tag and by",
        "the cluster's name and the tags EKS, Karpenter, the VPC CNI and the Load",
        "Balancer Controller add (docs/adr/0008).",
        "",
        "| Kind | Left |",
        "|---|---|",
    ]
    lines += [f"| {title} | {len(items)} |" for title, items in results]
    lines.append("")
    for title, items in results:
        if items:
            lines.append(f"**{title}:**")
            lines += [f"- `{item}`" for item in items]
            lines.append("")
    lines.append(f"**{left} resource(s) left.**" if left else "**Nothing left.**")
    return "\n".join(lines) + "\n"


def wait(found: Callable[[], list[str]], what: str, timeout_s: int, interval_s: int = 10) -> int:
    start = time.monotonic()
    while True:
        items = found()
        if not items:
            print(f"No {what} left after {time.monotonic() - start:.0f} s.")
            return 0
        if time.monotonic() - start > timeout_s:
            print(f"Still {len(items)} {what} after {timeout_s} s:", *items, sep="\n  ")
            return 1
        print(f"  {len(items)} {what} left...")
        time.sleep(interval_s)


# What costs money while it exists, for the reaper test (watch).
BILLABLE_KINDS: list[tuple[str, str]] = [
    ("EKS cluster", "clusters"),
    ("Instance", "instances"),
    ("Volume", "volumes"),
    ("Elastic IP", "elastic_ips"),
    ("Load balancer", "load_balancers"),
]


def _offset(when: datetime, expires: datetime) -> str:
    seconds = int((when - expires).total_seconds())
    sign = "-" if seconds < 0 else "+"
    return f"{sign}{abs(seconds) // 60}:{abs(seconds) % 60:02d}"


def watch(
    checker: Checker,
    expires: datetime,
    interval_s: int,
    timeout_s: int,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[list[str], datetime | None]:
    """Log every appearance, state change and disappearance of a billable
    resource until none is left. Returns the log and when that happened."""
    events: list[str] = []
    last: dict[str, str] = {}
    start: datetime | None = None
    while True:
        now = clock()
        start = start or now
        current = {}
        for kind, method in BILLABLE_KINDS:
            for label in getattr(checker, method)():
                current[f"{kind} {label.split(' ', 1)[0]}"] = label
        stamp = f"{now:%H:%M:%S} ({_offset(now, expires)})"
        for key, label in current.items():
            if last.get(key) != label:
                detail = label.split(" ", 1)[1] if " " in label else "(present)"
                events.append(f"{stamp} {key} {detail}")
        for key in last.keys() - current.keys():
            events.append(f"{stamp} {key}: gone")
        print(f"{stamp} {len(current)} billable", flush=True)
        last = current
        if not current:
            return events, now
        if (now - start).total_seconds() > timeout_s:
            events.append(f"{stamp} stopped watching with {len(current)} left")
            return events, None
        sleep(interval_s)


def watch_report(cluster: str, expires: datetime, events: list[str], clear: datetime | None) -> str:
    lines = [
        f"# Reaper test: {cluster}, expiry {expires:%d %B %Y, %H:%M:%S} UTC",
        "",
        "`python scripts/leftovers.py watch`: the billable kinds (EKS cluster,",
        "instances, volumes, Elastic IPs, load balancers), by the `Project` tag and",
        "by the cluster's name, listed every minute. Each line is a change, with",
        "the time and minutes:seconds after expiry.",
        "",
        "```",
        *events,
        "```",
        "",
    ]
    if clear:
        lines.append(
            f"**Nothing billable left at {clear:%H:%M:%S} UTC, "
            f"{_offset(clear, expires)} after expiry.**"
        )
    else:
        lines.append("**Billable resources were still there when the watch stopped.**")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["check", "wait-nodes", "wait-load-balancers", "watch"])
    parser.add_argument("--cluster", default="eksp-platform")
    parser.add_argument("--save", type=Path, help="directory to write the report to")
    parser.add_argument("--timeout", type=int, default=900, help="seconds, for the wait commands")
    parser.add_argument("--expires", type=datetime.fromisoformat, help="for watch: the expiry")
    parser.add_argument("--interval", type=int, default=60, help="seconds, for watch")
    args = parser.parse_args(argv)

    checker = Checker(args.cluster)
    if args.command == "wait-nodes":
        return wait(checker.karpenter_nodes, "Karpenter instances", args.timeout)
    if args.command == "wait-load-balancers":
        return wait(checker.controller_load_balancers, "controller load balancers", args.timeout)
    if args.command == "watch":
        if args.expires is None:
            parser.error("watch needs --expires")
        expires = args.expires.astimezone(UTC)
        events, clear = watch(checker, expires, args.interval, args.timeout)
        text = watch_report(args.cluster, expires, events, clear)
        print(text)
        if args.save:
            args.save.mkdir(parents=True, exist_ok=True)
            path = args.save / f"m2-reaper-watch-{expires:%Y-%m-%dT%H%MZ}.md"
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"Saved {path}")
        return 0 if clear else 1

    when = datetime.now(UTC)
    results = checker.run()
    text = report(args.cluster, results, when)
    print(text)
    if args.save:
        args.save.mkdir(parents=True, exist_ok=True)
        path = args.save / f"m2-leftovers-{when:%Y-%m-%dT%H%MZ}.md"
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"Saved {path}")
    return 1 if any(items for _, items in results) else 0


if __name__ == "__main__":
    sys.exit(main())
