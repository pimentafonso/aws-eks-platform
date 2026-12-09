"""TTL reaper: delete the platform's billable resources once they have expired.

Adapted from the TTL reaper of aws-hub-spoke-network-lab
(https://github.com/pimentafonso/aws-hub-spoke-network-lab, src/reaper/handler.py
at commit d1a82dc), MIT licence, by the same author. This copy drops the lab's
VPN, Transit Gateway, endpoint service and Route 53 Resolver kinds, and adds
EKS clusters, RDS instances, and the instances and load balancers that
Karpenter and the AWS Load Balancer Controller create (docs/adr/0002).

Runs every 15 minutes from EventBridge Scheduler (see infra/account). A
resource is a candidate when it carries the project's Project tag; it is
expired when its ExpiresAt tag has passed, when the tag is missing or invalid,
or when it is older than the hard cap (MAX_AGE_HOURS) whatever the tag says.

Resources made inside Kubernetes (Karpenter's instances, the controller's load
balancers) get their tags from manifests in git, which cannot hold a session's
expiry. They carry the Project tag and the name of their cluster, and take
their expiry from the cluster's ExpiresAt; once the cluster is gone, they have
expired. They are deleted only after their cluster has started deleting, so
that Karpenter and the controller are no longer running to replace them.

Only resources that bill by the hour or by the GB are deleted, most expensive
first. Free resources (VPCs, subnets, security groups, launch templates, IAM
roles, log groups, S3 buckets) are left for `platform.sh destroy`, except where
one blocks a billable delete: an EKS cluster's node groups and Fargate profiles
go before it, and an Elastic IP left on a detached network interface is
disassociated before it is released.

The reaper never trusts a list alone: the Resource Groups Tagging API keeps
returning resources for a while after they are deleted, so every resource is
read from its own service, with its current state, on every pass.

Also runs locally:
    python src/reaper/handler.py --list     every billable resource, expired or not
    python src/reaper/handler.py --check    the same, exit 1 if any exist
    python src/reaper/handler.py --dry-run  what a reaper run would delete now
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import os
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3
from botocore.exceptions import ClientError

PROJECT = os.environ.get("PROJECT", "aws-eks-platform")
# Cluster names start with this prefix; it identifies controller-made resources.
PREFIX = os.environ.get("PREFIX", "eksp")
MAX_AGE = timedelta(hours=float(os.environ.get("MAX_AGE_HOURS", "10")))
TOPIC_ARN = os.environ.get("TOPIC_ARN", "")
PASS_INTERVAL_S = 20
# Leave this much of the Lambda timeout for the last pass and the summary.
SAFETY_MARGIN_S = 60

# Tags that name the cluster a resource belongs to: Karpenter's instances
# (eks:eks-cluster-name), the Load Balancer Controller's load balancers
# (elbv2.k8s.aws/cluster), and managed node group instances (eks:cluster-name).
CLUSTER_TAGS = ("eks:eks-cluster-name", "elbv2.k8s.aws/cluster", "eks:cluster-name")
# A resource of a cluster in one of these states waits: whatever made it may
# still be running and would replace it.
CLUSTER_RUNNING = frozenset({"creating", "active", "updating", "pending"})
HELD = "held-by-cluster"

log = logging.getLogger("reaper")
log.setLevel(logging.INFO)


@dataclass(frozen=True)
class Resource:
    kind: str
    id: str
    state: str
    tags: dict[str, str]
    created: datetime | None = None
    # The eksp cluster this resource belongs to, from its tags, if any.
    cluster: str | None = None
    # False for a resource of an eksp cluster without the Project tag: the
    # reaper's permissions do not reach it, so it is reported, not deleted.
    ours: bool = True
    # A HELD resource's own state, for when its cluster is deleted.
    real_state: str | None = None

    def expiry_reason(
        self, now: datetime, clusters: Mapping[str, Resource] | None = None
    ) -> str | None:
        """Why this resource has expired, or None while it may keep running.

        A resource without its own ExpiresAt that belongs to a cluster takes
        the cluster's. `clusters` is every cluster that exists now; None means
        unknown, and then only the resource's own tags count.
        """
        raw = self.tags.get("ExpiresAt")
        source = ""
        if raw is None and self.cluster and clusters is not None:
            parent = clusters.get(self.cluster)
            if parent is None:
                return f"cluster {self.cluster} no longer exists"
            raw = parent.tags.get("ExpiresAt")
            source = f" (cluster {self.cluster})"
        if raw is None:
            return f"no ExpiresAt tag{source}"
        try:
            expires = datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        except ValueError:
            return f"invalid ExpiresAt {raw!r}{source}"
        if now >= expires:
            return f"expired at {raw}{source}"
        if self.created is not None and now - self.created >= MAX_AGE:
            return f"older than the {MAX_AGE.total_seconds() / 3600:g} h cap"
        return None


Clusters = Mapping[str, Resource]


@dataclass(frozen=True)
class Kind:
    """One billable resource type: how to list it and how to delete it."""

    name: str
    list: Callable[[Any, Clusters], Iterable[Resource]]
    delete: Callable[[Any, str], None]
    actionable: frozenset[str]  # states in which a delete call can succeed
    waiting: frozenset[str]  # states on the way out, or blocked for now


@dataclass
class Clients:
    ec2: Any
    elbv2: Any
    eks: Any
    rds: Any

    @classmethod
    def default(cls) -> Clients:
        return cls(
            ec2=boto3.client("ec2"),
            elbv2=boto3.client("elbv2"),
            eks=boto3.client("eks"),
            rds=boto3.client("rds"),
        )


def _tags(items: list[dict] | None) -> dict[str, str]:
    return {t["Key"]: t["Value"] for t in items or []}


def _ours(tags: dict[str, str]) -> bool:
    return tags.get("Project") == PROJECT


def _cluster_of(tags: dict[str, str]) -> str | None:
    for key in CLUSTER_TAGS:
        name = tags.get(key)
        if name and name.startswith(PREFIX):
            return name
    return None


TAG_FILTER = [{"Name": "tag:Project", "Values": [PROJECT]}]


def _pages(client: Any, operation: str, key: str, **kwargs: Any) -> Iterator[dict]:
    for page in client.get_paginator(operation).paginate(**kwargs):
        yield from page.get(key, [])


# --- listers: every one re-checks the tag, whatever the server filter did ---


def _clusters(c: Clients) -> dict[str, Resource]:
    """Every EKS cluster with the Project tag or the project's name prefix."""
    found = {}
    for name in _pages(c.eks, "list_clusters", "clusters"):
        try:
            cluster = c.eks.describe_cluster(name=name)["cluster"]
        except ClientError as e:
            if e.response["Error"]["Code"] == "ResourceNotFoundException":
                continue  # deleted between the list and the read
            raise
        tags = cluster.get("tags") or {}
        if _ours(tags) or name.startswith(PREFIX):
            found[name] = Resource(
                "eks-cluster",
                name,
                cluster["status"].lower(),
                tags,
                cluster.get("createdAt"),
                ours=_ours(tags),
            )
    return found


def _eks_clusters(c: Clients, clusters: Clusters) -> Iterator[Resource]:
    yield from clusters.values()


def _delete_cluster(c: Clients, name: str) -> None:
    """Delete a cluster's Fargate profiles and node groups, then the cluster:
    EKS refuses to delete a cluster that still has either. They take minutes
    to go, so the cluster itself is deleted on a later pass or run."""
    busy = False
    for profile in _pages(c.eks, "list_fargate_profiles", "fargateProfileNames", clusterName=name):
        busy = True
        _ignore_in_progress(
            lambda p=profile: c.eks.delete_fargate_profile(clusterName=name, fargateProfileName=p)
        )
    for group in _pages(c.eks, "list_nodegroups", "nodegroups", clusterName=name):
        busy = True
        _ignore_in_progress(
            lambda g=group: c.eks.delete_nodegroup(clusterName=name, nodegroupName=g)
        )
    if busy:
        raise ClientError({"Error": {"Code": "NodeGroupsOrProfilesDeleting"}}, "DeleteCluster")
    c.eks.delete_cluster(name=name)


def _ignore_in_progress(call: Callable[[], Any]) -> None:
    """A node group or profile already deleting refuses a second delete."""
    try:
        call()
    except ClientError as e:
        if e.response["Error"]["Code"] not in (
            "ResourceInUseException",
            "ResourceNotFoundException",
        ):
            raise


def _db_instances(c: Clients, clusters: Clusters) -> Iterator[Resource]:
    for db in _pages(c.rds, "describe_db_instances", "DBInstances"):
        tags = _tags(db.get("TagList"))
        if _ours(tags):
            yield Resource(
                "db-instance",
                db["DBInstanceIdentifier"],
                db["DBInstanceStatus"],
                tags,
                db.get("InstanceCreateTime"),
            )


def _delete_db_instance(c: Clients, identifier: str) -> None:
    # No final snapshot, and no automated backups left behind: both would bill
    # for storage. An instance with deletion protection on is refused, and
    # reported: the reaper cannot turn the protection off.
    c.rds.delete_db_instance(
        DBInstanceIdentifier=identifier, SkipFinalSnapshot=True, DeleteAutomatedBackups=True
    )


def _vpc_endpoints(c: Clients, clusters: Clusters) -> Iterator[Resource]:
    for e in _pages(c.ec2, "describe_vpc_endpoints", "VpcEndpoints", Filters=TAG_FILTER):
        tags = _tags(e.get("Tags"))
        # Gateway endpoints (S3, DynamoDB) are free.
        if _ours(tags) and e.get("VpcEndpointType") != "Gateway":
            yield Resource(
                "vpc-endpoint",
                e["VpcEndpointId"],
                e["State"].lower(),
                tags,
                e.get("CreationTimestamp"),
                _cluster_of(tags),
            )


def _load_balancers(c: Clients, clusters: Clusters) -> Iterator[Resource]:
    lbs = list(_pages(c.elbv2, "describe_load_balancers", "LoadBalancers"))
    for i in range(0, len(lbs), 20):
        batch = lbs[i : i + 20]
        described = c.elbv2.describe_tags(ResourceArns=[lb["LoadBalancerArn"] for lb in batch])
        tags_by_arn = {d["ResourceArn"]: _tags(d.get("Tags")) for d in described["TagDescriptions"]}
        for lb in batch:
            tags = tags_by_arn.get(lb["LoadBalancerArn"], {})
            cluster = _cluster_of(tags)
            if _ours(tags) or cluster:
                yield Resource(
                    "load-balancer",
                    lb["LoadBalancerArn"],
                    lb.get("State", {}).get("Code", "active"),
                    tags,
                    lb.get("CreatedTime"),
                    cluster,
                    _ours(tags),
                )


def _nat_gateways(c: Clients, clusters: Clusters) -> Iterator[Resource]:
    for n in _pages(c.ec2, "describe_nat_gateways", "NatGateways", Filter=TAG_FILTER):
        tags = _tags(n.get("Tags"))
        if _ours(tags):
            yield Resource("nat-gateway", n["NatGatewayId"], n["State"], tags, n.get("CreateTime"))


def _flow_logs(c: Clients, clusters: Clusters) -> Iterator[Resource]:
    for f in _pages(c.ec2, "describe_flow_logs", "FlowLogs", Filters=TAG_FILTER):
        tags = _tags(f.get("Tags"))
        if _ours(tags):
            yield Resource(
                "flow-log", f["FlowLogId"], f["FlowLogStatus"].lower(), tags, f.get("CreationTime")
            )


def _instances(c: Clients, clusters: Clusters) -> Iterator[Resource]:
    """Instances with the Project tag, and every instance Karpenter launched
    for a cluster with the project's prefix, tagged or not."""
    seen = set()
    for filters in (TAG_FILTER, [{"Name": "tag-key", "Values": ["eks:eks-cluster-name"]}]):
        for r in _pages(c.ec2, "describe_instances", "Reservations", Filters=filters):
            for i in r["Instances"]:
                tags = _tags(i.get("Tags"))
                cluster = _cluster_of(tags)
                if i["InstanceId"] in seen or not (_ours(tags) or cluster):
                    continue
                seen.add(i["InstanceId"])
                yield Resource(
                    "instance",
                    i["InstanceId"],
                    i["State"]["Name"],
                    tags,
                    i.get("LaunchTime"),
                    cluster,
                    _ours(tags),
                )


def _elastic_ips(c: Clients, clusters: Clusters) -> Iterator[Resource]:
    for a in c.ec2.describe_addresses(Filters=TAG_FILTER)["Addresses"]:
        tags = _tags(a.get("Tags"))
        if _ours(tags):
            yield Resource(
                "elastic-ip", a["AllocationId"], _address_state(c, a), tags, None, _cluster_of(tags)
            )


def _address_state(c: Clients, address: dict) -> str:
    """unassociated, stranded (on a network interface no longer attached to
    anything, so it holds the address forever), or associated (in use, by an
    instance or by a NAT gateway being deleted, say: released on a later pass)."""
    if not address.get("AssociationId"):
        return "unassociated"
    eni = address.get("NetworkInterfaceId")
    if address.get("InstanceId") or not eni:
        return "associated"
    try:
        interfaces = c.ec2.describe_network_interfaces(NetworkInterfaceIds=[eni])
    except ClientError:
        return "associated"
    status = interfaces["NetworkInterfaces"][0].get("Status")
    return "stranded" if status == "available" else "associated"


def _release_address(c: Clients, allocation_id: str) -> None:
    address = c.ec2.describe_addresses(AllocationIds=[allocation_id])["Addresses"][0]
    if address.get("AssociationId"):
        c.ec2.disassociate_address(AssociationId=address["AssociationId"])
    c.ec2.release_address(AllocationId=allocation_id)


def _volumes(c: Clients, clusters: Clusters) -> Iterator[Resource]:
    for v in _pages(c.ec2, "describe_volumes", "Volumes", Filters=TAG_FILTER):
        tags = _tags(v.get("Tags"))
        if _ours(tags):
            yield Resource(
                "volume", v["VolumeId"], v["State"], tags, v.get("CreateTime"), _cluster_of(tags)
            )


# Most expensive first, and dependencies before what they depend on. The
# cluster goes first: until it is deleting, its own instances and load
# balancers wait (HELD), because Karpenter and the controller would replace
# them. NAT gateways and instances go before their Elastic IPs.
KINDS: list[Kind] = [
    Kind(
        "eks-cluster",  # $0.10/h, and its node groups' instances
        _eks_clusters,
        _delete_cluster,
        frozenset({"active", "failed"}),
        frozenset({"creating", "updating", "pending", "deleting"}),
    ),
    Kind(
        "db-instance",
        _db_instances,
        _delete_db_instance,
        frozenset(
            {
                "available",
                "stopped",
                "failed",
                "storage-full",
                "incompatible-network",
                "incompatible-parameters",
                "incompatible-restore",
                "backing-up",
            }
        ),
        frozenset(
            {
                "creating",
                "deleting",
                "modifying",
                "rebooting",
                "starting",
                "stopping",
                "upgrading",
                "maintenance",
                "configuring-enhanced-monitoring",
                "configuring-log-exports",
                "storage-optimization",
                "resetting-master-credentials",
                "renaming",
            }
        ),
    ),
    Kind(
        "load-balancer",
        _load_balancers,
        lambda c, i: c.elbv2.delete_load_balancer(LoadBalancerArn=i),
        frozenset({"active", "active_impaired", "provisioning", "failed"}),
        frozenset(),
    ),
    Kind(
        "nat-gateway",
        _nat_gateways,
        lambda c, i: c.ec2.delete_nat_gateway(NatGatewayId=i),
        frozenset({"pending", "available"}),
        frozenset({"deleting"}),
    ),
    Kind(
        "vpc-endpoint",
        _vpc_endpoints,
        lambda c, i: c.ec2.delete_vpc_endpoints(VpcEndpointIds=[i]),
        frozenset({"available", "pending", "pendingacceptance", "rejected", "failed"}),
        frozenset({"deleting"}),
    ),
    Kind(
        "flow-log",
        _flow_logs,
        lambda c, i: c.ec2.delete_flow_logs(FlowLogIds=[i]),
        frozenset({"active"}),
        frozenset(),
    ),
    Kind(
        "instance",
        _instances,
        lambda c, i: c.ec2.terminate_instances(InstanceIds=[i]),
        frozenset({"pending", "running", "stopping", "stopped"}),
        frozenset({"shutting-down"}),
    ),
    Kind(
        "elastic-ip",
        _elastic_ips,
        _release_address,
        frozenset({"unassociated", "stranded"}),
        frozenset({"associated"}),
    ),
    Kind(
        "volume",
        _volumes,
        lambda c, i: c.ec2.delete_volume(VolumeId=i),
        frozenset({"available", "error"}),
        frozenset({"creating", "in-use", "deleting"}),
    ),
]


@dataclass
class Found:
    """What one look at the account found."""

    resources: list[tuple[Kind, Resource]]
    clusters: dict[str, Resource]


def look(clients: Clients) -> Found:
    """Every billable project resource that still exists, expired or not.

    A resource of a cluster that is still running is marked HELD: it waits
    until the cluster has started deleting.
    """
    clusters = _clusters(clients)
    found = []
    for kind in KINDS:
        for r in kind.list(clients, clusters):
            if r.state not in kind.actionable and r.state not in kind.waiting:
                continue
            parent = clusters.get(r.cluster) if r.cluster else None
            if parent is not None and parent.state in CLUSTER_RUNNING:
                r = dataclasses.replace(r, state=HELD, real_state=r.state)
            found.append((kind, r))
    return Found(found, clusters)


def existing(clients: Clients) -> list[tuple[Kind, Resource]]:
    return look(clients).resources


@dataclass
class Report:
    deleted: list[dict] = field(default_factory=list)
    remaining: list[dict] = field(default_factory=list)
    # Expired resources of a project cluster that lack the Project tag: the
    # reaper is not allowed to delete them, so they need a person.
    not_ours: list[dict] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)
    passes: int = 0
    dry_run: bool = False

    @property
    def quiet(self) -> bool:
        return not (self.deleted or self.remaining or self.errors or self.not_ours)

    def summary(self) -> str:
        verb = "Would delete" if self.dry_run else "Deleted"
        lines = [f"{verb} {len(self.deleted)} expired resource(s) in {self.passes} pass(es)."]
        lines += [f"- {d['kind']} {d['id']}: {d['reason']}" for d in self.deleted]
        if self.remaining:
            lines.append(f"Still present ({len(self.remaining)}), retried on the next run:")
            lines += [f"- {r['kind']} {r['id']} ({r['state']})" for r in self.remaining]
        if self.not_ours:
            lines.append(
                f"Expired but without the Project tag ({len(self.not_ours)}), "
                "so not deleted: delete by hand"
            )
            lines += [f"- {r['kind']} {r['id']}: {r['reason']}" for r in self.not_ours]
        if self.errors:
            lines.append("Errors:")
            lines += [f"- {rid}: {err}" for rid, err in self.errors.items()]
        return "\n".join(lines)


def reap(
    clients: Clients,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    seconds_left: Callable[[], float] = lambda: 0,
    sleep: Callable[[float], None] = time.sleep,
    dry_run: bool = False,
) -> Report:
    """Delete expired resources, pass after pass, until none is left or time runs out.

    A pass deletes whatever can be deleted now. Resources that are on their
    way out, or blocked by another (an Elastic IP still held by a NAT gateway
    being deleted, a node held by its running cluster), are picked up by a
    later pass.

    A cluster's held resources are released in the pass that deletes the
    cluster. EKS accepts that delete only once the node groups are gone,
    and with them the controllers that would replace a node or a load
    balancer; waiting for the next run instead left Karpenter's nodes
    holding EKS's cluster security group, which then outlived the cluster
    and blocked its VPC (M2, docs/results/m2-session-b2-2026-12-09.md).
    """
    report = Report(dry_run=dry_run)
    requested: set[str] = set()
    released: set[str] = set()  # clusters deleted in this run
    while True:
        report.passes += 1
        remaining, not_ours = [], []
        found = look(clients)
        for kind, r in found.resources:
            reason = r.expiry_reason(now(), found.clusters)
            if r.state == HELD and r.cluster in released:
                r = dataclasses.replace(r, state=r.real_state or HELD)
                reason = reason or f"cluster {r.cluster} is being deleted"
            if reason is None:
                continue
            if not r.ours:
                # A managed node group's instances go with the node group.
                if r.state != HELD:
                    not_ours.append({"kind": r.kind, "id": r.id, "reason": reason})
                continue
            if r.state in kind.actionable and r.id not in requested:
                try:
                    if not dry_run:
                        kind.delete(clients, r.id)
                except ClientError as e:
                    report.errors[r.id] = e.response["Error"]["Code"]
                else:
                    requested.add(r.id)
                    if kind.name == "eks-cluster":
                        released.add(r.id)
                    report.errors.pop(r.id, None)
                    report.deleted.append({"kind": r.kind, "id": r.id, "reason": reason})
                    continue
            remaining.append({"kind": r.kind, "id": r.id, "state": r.state})
        report.remaining, report.not_ours = remaining, not_ours
        if dry_run or not remaining or seconds_left() < PASS_INTERVAL_S + SAFETY_MARGIN_S:
            return report
        sleep(PASS_INTERVAL_S)


def handler(event: dict, context: Any) -> dict:
    dry_run = os.environ.get("DRY_RUN", "false").lower() == "true"
    report = reap(
        Clients.default(),
        seconds_left=lambda: context.get_remaining_time_in_millis() / 1000,
        dry_run=dry_run,
    )
    result = {
        "deleted": report.deleted,
        "remaining": report.remaining,
        "not_ours": report.not_ours,
        "errors": report.errors,
        "passes": report.passes,
        "dry_run": dry_run,
    }
    log.info(json.dumps(result, default=str))
    if not report.quiet and TOPIC_ARN:
        boto3.client("sns").publish(
            TopicArn=TOPIC_ARN,
            Subject=f"{PREFIX} reaper: {len(report.deleted)} deleted, "
            f"{len(report.remaining) + len(report.not_ours)} left",
            Message=report.summary(),
        )
    return result


def _expires(r: Resource, clusters: Clusters) -> str:
    """When a resource that has not expired will, for --list."""
    own = r.tags.get("ExpiresAt")
    if own is None and r.cluster in clusters:
        return f"expires {clusters[r.cluster].tags.get('ExpiresAt')} (cluster {r.cluster})"
    return f"expires {own}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true", help="list billable project resources")
    mode.add_argument("--check", action="store_true", help="like --list, exit 1 if any exist")
    mode.add_argument("--dry-run", action="store_true", help="show what a run would delete")
    args = parser.parse_args(argv)

    clients = Clients.default()
    if args.dry_run:
        print(reap(clients, dry_run=True).summary())
        return 0
    now = datetime.now(UTC)
    found = look(clients)
    for _, r in found.resources:
        reason = r.expiry_reason(now, found.clusters) or _expires(r, found.clusters)
        owner = "" if r.ours else "  (no Project tag)"
        print(f"{r.kind:14} {r.id}  {r.state:16} {reason}{owner}")
    print(f"{len(found.resources)} billable project resource(s) found.")
    return 1 if args.check and found.resources else 0


if __name__ == "__main__":
    logging.basicConfig()
    sys.exit(main())
