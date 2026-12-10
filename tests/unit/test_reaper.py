"""The reaper's logic against moto. Moto missed real problems twice in
aws-hub-spoke-network-lab, so these show the logic, not that it works against
AWS: that is what the real tests in docs/measurements.md are for."""

from datetime import UTC, datetime, timedelta

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

from reaper import handler
from reaper.handler import HELD, Clients, Resource, reap

REGION = "eu-west-1"
# moto stamps real creation times, so the test clock is the real one too.
NOW = datetime.now(UTC).replace(microsecond=0)
CLUSTER = "eksp-test"


def stamp(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


PAST = stamp(NOW - timedelta(hours=1))
FUTURE = stamp(NOW + timedelta(hours=4))


def project_tags(expires=PAST, project=handler.PROJECT):
    tags = [{"Key": "Project", "Value": project}]
    if expires is not None:
        tags.append({"Key": "ExpiresAt", "Value": expires})
    return tags


def as_dict(tags):
    return {t["Key"]: t["Value"] for t in tags}


def spec(resource_type, tags):
    return [{"ResourceType": resource_type, "Tags": tags}]


# --- expiry rules ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("tags", "created", "expected"),
    [
        ({"ExpiresAt": FUTURE}, None, None),
        ({"ExpiresAt": PAST}, None, f"expired at {PAST}"),
        ({"ExpiresAt": stamp(NOW)}, None, f"expired at {stamp(NOW)}"),
        ({}, None, "no ExpiresAt tag"),
        ({"ExpiresAt": "tomorrow"}, None, "invalid ExpiresAt 'tomorrow'"),
        ({"ExpiresAt": FUTURE}, NOW - timedelta(hours=9, minutes=59), None),
        ({"ExpiresAt": FUTURE}, NOW - timedelta(hours=10), "older than the 10 h cap"),
    ],
)
def test_expiry_reason(tags, created, expected):
    assert Resource("instance", "i-1", "running", tags, created).expiry_reason(NOW) == expected


def _cluster(expires):
    tags = {"Project": handler.PROJECT}
    if expires:
        tags["ExpiresAt"] = expires
    return {CLUSTER: Resource("eks-cluster", CLUSTER, "active", tags, NOW)}


@pytest.mark.parametrize(
    ("own", "clusters", "expected"),
    [
        # A Karpenter node has no ExpiresAt of its own: it takes its cluster's.
        ({}, _cluster(FUTURE), None),
        ({}, _cluster(PAST), f"expired at {PAST} (cluster {CLUSTER})"),
        ({}, _cluster(None), f"no ExpiresAt tag (cluster {CLUSTER})"),
        ({}, {}, f"cluster {CLUSTER} no longer exists"),
        # Its own tag, if it has one, wins.
        ({"ExpiresAt": PAST}, _cluster(FUTURE), f"expired at {PAST}"),
        ({"ExpiresAt": FUTURE}, {}, None),
    ],
)
def test_expiry_from_the_cluster(own, clusters, expected):
    node = Resource("instance", "i-1", "running", {"Project": "p", **own}, NOW, CLUSTER)
    assert node.expiry_reason(NOW, clusters) == expected


def test_the_cap_counts_from_the_resources_own_creation():
    old = Resource("instance", "i-1", "running", {}, NOW - timedelta(hours=11), CLUSTER)
    assert old.expiry_reason(NOW, _cluster(FUTURE)) == "older than the 10 h cap"


# --- against a mocked account -----------------------------------------------------


@pytest.fixture
def aws(monkeypatch):
    for key in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        yield Clients(
            ec2=boto3.client("ec2"),
            elbv2=boto3.client("elbv2"),
            eks=boto3.client("eks"),
            rds=boto3.client("rds"),
        )


def network(c):
    vpc = c.ec2.create_vpc(CidrBlock="10.0.0.0/16")["Vpc"]["VpcId"]
    subnets = [
        c.ec2.create_subnet(VpcId=vpc, CidrBlock=cidr, AvailabilityZone=f"{REGION}{az}")["Subnet"][
            "SubnetId"
        ]
        for cidr, az in (("10.0.1.0/24", "a"), ("10.0.2.0/24", "b"))
    ]
    return vpc, subnets


def make_cluster(c, subnets, tags, name=CLUSTER, nodegroup=True, fargate=True):
    role = "arn:aws:iam::123456789012:role/eksp-cluster"
    c.eks.create_cluster(
        name=name,
        roleArn=role,
        resourcesVpcConfig={"subnetIds": subnets},
        tags=as_dict(tags),
    )
    if nodegroup:
        c.eks.create_nodegroup(
            clusterName=name,
            nodegroupName="system",
            subnets=subnets,
            nodeRole=role,
            tags=as_dict(tags),
        )
    if fargate:
        c.eks.create_fargate_profile(
            clusterName=name,
            fargateProfileName="karpenter",
            podExecutionRoleArn=role,
            subnets=subnets,
            selectors=[{"namespace": "karpenter"}],
            tags=as_dict(tags),
        )


def make_db(c, tags, identifier="eksp-notes", protected=False):
    c.rds.create_db_instance(
        DBInstanceIdentifier=identifier,
        DBInstanceClass="db.t4g.micro",
        Engine="postgres",
        MasterUsername="notes",
        MasterUserPassword="not-a-real-password",
        AllocatedStorage=20,
        DeletionProtection=protected,
        Tags=tags,
    )


def karpenter_node(c, subnet, tags, cluster=CLUSTER):
    """An instance as Karpenter tags it: the EC2NodeClass's tags from git
    (Project, no ExpiresAt) and Karpenter's own."""
    return c.ec2.run_instances(
        ImageId="ami-12c6146b",
        MinCount=1,
        MaxCount=1,
        SubnetId=subnet,
        TagSpecifications=spec(
            "instance",
            [
                *tags,
                {"Key": "eks:eks-cluster-name", "Value": cluster},
                {"Key": "karpenter.sh/nodepool", "Value": "default"},
            ],
        ),
    )["Instances"][0]["InstanceId"]


def controller_alb(c, subnets, tags, cluster=CLUSTER):
    """A load balancer as the Load Balancer Controller tags it."""
    return c.elbv2.create_load_balancer(
        Name="k8s-notes-api",
        Type="application",
        Subnets=subnets,
        Tags=[*tags, {"Key": "elbv2.k8s.aws/cluster", "Value": cluster}],
    )["LoadBalancers"][0]["LoadBalancerArn"]


def build_platform(c, expires=PAST, project=handler.PROJECT):
    """One of each billable kind made outside Kubernetes, all with the given tags."""
    tags = project_tags(expires, project)
    ec2 = c.ec2
    vpc, subnets = network(c)
    make_cluster(c, subnets, tags)
    make_db(c, tags)
    nat_eip = ec2.allocate_address(Domain="vpc")["AllocationId"]
    ec2.create_nat_gateway(
        SubnetId=subnets[0], AllocationId=nat_eip, TagSpecifications=spec("natgateway", tags)
    )
    ec2.allocate_address(Domain="vpc", TagSpecifications=spec("elastic-ip", tags))
    # The NAT instance.
    ec2.run_instances(
        ImageId="ami-12c6146b",
        MinCount=1,
        MaxCount=1,
        SubnetId=subnets[0],
        TagSpecifications=spec("instance", tags),
    )
    ec2.create_volume(AvailabilityZone=f"{REGION}a", Size=8, TagSpecifications=spec("volume", tags))
    ec2.create_vpc_endpoint(
        VpcId=vpc,
        ServiceName=f"com.amazonaws.{REGION}.ssm",
        VpcEndpointType="Interface",
        SubnetIds=[subnets[0]],
        TagSpecifications=spec("vpc-endpoint", tags),
    )
    boto3.client("s3").create_bucket(
        Bucket="flow-log-bucket", CreateBucketConfiguration={"LocationConstraint": REGION}
    )
    ec2.create_flow_logs(
        ResourceIds=[vpc],
        ResourceType="VPC",
        TrafficType="ALL",
        LogDestinationType="s3",
        LogDestination="arn:aws:s3:::flow-log-bucket",
        TagSpecifications=spec("vpc-flow-log", tags),
    )
    c.elbv2.create_load_balancer(Name="eksp-nlb", Type="network", Subnets=subnets, Tags=tags)
    return vpc, subnets


def kinds(c):
    return sorted(r.kind for _, r in handler.existing(c))


ALL_KINDS = sorted(
    [
        "db-instance",
        "eks-cluster",
        "elastic-ip",
        "flow-log",
        "instance",
        "load-balancer",
        "nat-gateway",
        "volume",
        "vpc-endpoint",
    ]
)


def run(c, **kwargs):
    budget = iter(range(1000, 0, -100))  # ten passes at most
    return reap(
        c, now=lambda: NOW, seconds_left=lambda: next(budget, 0), sleep=lambda s: None, **kwargs
    )


def test_existing_finds_every_billable_kind(aws):
    build_platform(aws)
    assert kinds(aws) == ALL_KINDS


def test_expired_platform_is_deleted(aws):
    build_platform(aws)
    report = run(aws)
    assert sorted(d["kind"] for d in report.deleted) == ALL_KINDS
    assert report.errors == {}
    assert report.remaining == []
    assert kinds(aws) == []


def test_platform_within_its_expiry_is_left_alone(aws):
    build_platform(aws, expires=FUTURE)
    report = run(aws)
    assert report.quiet
    assert kinds(aws) == ALL_KINDS


def test_other_projects_are_never_touched(aws):
    build_platform(aws, project="aws-hub-spoke-network-lab")
    report = run(aws)
    # The cluster's name has this project's prefix, so it is reported, not deleted.
    assert report.deleted == []
    assert report.not_ours == [
        {"kind": "eks-cluster", "id": CLUSTER, "reason": f"expired at {PAST}"}
    ]
    assert len(aws.ec2.describe_instances()["Reservations"]) == 1
    assert len(aws.rds.describe_db_instances()["DBInstances"]) == 1
    assert aws.eks.list_clusters()["clusters"] == [CLUSTER]


def test_missing_expiry_counts_as_expired(aws):
    build_platform(aws, expires=None)
    assert len(run(aws).deleted) == len(ALL_KINDS)


def test_dry_run_deletes_nothing(aws):
    build_platform(aws)
    report = run(aws, dry_run=True)
    assert len(report.deleted) == len(ALL_KINDS)
    assert report.passes == 1
    assert kinds(aws) == ALL_KINDS
    assert report.summary().startswith(f"Would delete {len(ALL_KINDS)}")


def test_failed_delete_is_reported_and_retried(aws, monkeypatch):
    build_platform(aws)
    calls = {"n": 0}
    real = aws.ec2.delete_nat_gateway

    def flaky(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ClientError({"Error": {"Code": "DependencyViolation"}}, "DeleteNatGateway")
        return real(**kwargs)

    monkeypatch.setattr(aws.ec2, "delete_nat_gateway", flaky)
    report = run(aws)
    assert calls["n"] == 2
    assert report.errors == {}
    assert "nat-gateway" in [d["kind"] for d in report.deleted]


def test_blocked_resources_are_left_for_the_next_run(aws):
    build_platform(aws)
    # Associate the tagged Elastic IP with the instance: it stays blocked.
    eip = aws.ec2.describe_addresses(Filters=handler.TAG_FILTER)["Addresses"][0]
    instance = aws.ec2.describe_instances()["Reservations"][0]["Instances"][0]["InstanceId"]
    aws.ec2.associate_address(AllocationId=eip["AllocationId"], InstanceId=instance)
    report = reap(aws, now=lambda: NOW, seconds_left=lambda: 0, sleep=lambda s: None)
    assert report.passes == 1
    assert {"kind": "elastic-ip", "id": eip["AllocationId"], "state": "associated"} in (
        report.remaining
    )
    assert "Still present" in report.summary()


def test_an_address_on_a_detached_interface_is_released(aws):
    # In the network lab a router's Elastic IP sat on its own network
    # interface, which outlived the instance (24 November 2026).
    tags = project_tags()
    _, subnets = network(aws)
    eni = aws.ec2.create_network_interface(
        SubnetId=subnets[0], TagSpecifications=spec("network-interface", tags)
    )["NetworkInterface"]["NetworkInterfaceId"]
    eip = aws.ec2.allocate_address(Domain="vpc", TagSpecifications=spec("elastic-ip", tags))
    aws.ec2.associate_address(AllocationId=eip["AllocationId"], NetworkInterfaceId=eni)

    assert [r.state for _, r in handler.existing(aws)] == ["stranded"]
    report = run(aws)
    assert report.deleted == [
        {"kind": "elastic-ip", "id": eip["AllocationId"], "reason": f"expired at {PAST}"}
    ]
    assert kinds(aws) == []


# --- EKS ---------------------------------------------------------------------


def test_node_groups_and_fargate_profiles_go_before_the_cluster(aws):
    _, subnets = network(aws)
    make_cluster(aws, subnets, project_tags())
    deleted = []
    real = aws.eks.delete_cluster

    def record(**kwargs):
        assert aws.eks.list_nodegroups(clusterName=kwargs["name"])["nodegroups"] == []
        assert (
            aws.eks.list_fargate_profiles(clusterName=kwargs["name"])["fargateProfileNames"] == []
        )
        deleted.append(kwargs["name"])
        return real(**kwargs)

    aws.eks.delete_cluster = record
    report = run(aws)
    assert deleted == [CLUSTER]
    # Pass 1 deletes the node group and profile, and the cluster waits for them.
    assert report.passes == 2
    assert report.errors == {}
    assert aws.eks.list_clusters()["clusters"] == []


def test_a_cluster_waits_while_its_node_groups_are_deleting(aws, monkeypatch):
    # Real EKS takes minutes to delete a node group, and refuses a second delete.
    _, subnets = network(aws)
    make_cluster(aws, subnets, project_tags(), fargate=False)

    def already_deleting(**kwargs):
        raise ClientError({"Error": {"Code": "ResourceInUseException"}}, "DeleteNodegroup")

    monkeypatch.setattr(aws.eks, "delete_nodegroup", already_deleting)
    report = reap(aws, now=lambda: NOW, seconds_left=lambda: 0, sleep=lambda s: None)
    assert report.errors == {CLUSTER: "NodeGroupsOrProfilesDeleting"}
    assert report.remaining == [{"kind": "eks-cluster", "id": CLUSTER, "state": "active"}]
    assert aws.eks.list_clusters()["clusters"] == [CLUSTER]


def _set_cluster_status(aws, monkeypatch, status):
    real = aws.eks.describe_cluster

    def describe(**kwargs):
        result = real(**kwargs)
        result["cluster"]["status"] = status
        return result

    monkeypatch.setattr(aws.eks, "describe_cluster", describe)


def test_a_running_clusters_nodes_and_load_balancers_wait_for_it(aws, monkeypatch):
    # Karpenter and the controller would replace them while the cluster runs.
    _, subnets = network(aws)
    make_cluster(aws, subnets, project_tags(), fargate=False)
    git_tags = project_tags(expires=None)
    node = karpenter_node(aws, subnets[0], git_tags)
    alb = controller_alb(aws, subnets, git_tags)

    found = {r.id: r for _, r in handler.existing(aws)}
    assert found[node].state == HELD
    assert found[alb].state == HELD

    # While the node group is still deleting, the cluster cannot go, and its
    # node and load balancer wait with it.
    def still_deleting(**kwargs):
        raise ClientError({"Error": {"Code": "ResourceInUseException"}}, "DeleteNodegroup")

    monkeypatch.setattr(aws.eks, "delete_nodegroup", still_deleting)
    report = reap(aws, now=lambda: NOW, seconds_left=lambda: 0, sleep=lambda s: None)
    assert report.deleted == []
    assert {"kind": "instance", "id": node, "state": HELD} in report.remaining
    assert {"kind": "load-balancer", "id": alb, "state": HELD} in report.remaining


def test_the_pass_that_deletes_a_cluster_also_deletes_what_it_held(aws):
    # M2's forgotten cluster: the run that deleted the cluster ran out of time
    # before its Karpenter nodes were released, and they kept EKS's cluster
    # security group in use until the cluster had gone without it.
    _, subnets = network(aws)
    make_cluster(aws, subnets, project_tags(), nodegroup=False, fargate=False)
    git_tags = project_tags(expires=None)
    node = karpenter_node(aws, subnets[0], git_tags)
    alb = controller_alb(aws, subnets, git_tags)

    # One pass only, as when the node group took most of the run.
    report = reap(aws, now=lambda: NOW, seconds_left=lambda: 0, sleep=lambda s: None)
    assert report.passes == 1
    assert [d["id"] for d in report.deleted] == [CLUSTER, alb, node]
    reasons = {d["id"]: d["reason"] for d in report.deleted}
    assert reasons[node] == f"expired at {PAST} (cluster {CLUSTER})"
    assert report.errors == {}


def test_held_resources_of_a_cluster_past_its_age_cap_go_with_it(aws, monkeypatch):
    # The cluster expires by the 10-hour cap, not by its tag, so its new node
    # has no expiry to inherit: it goes because the cluster is going.
    _, subnets = network(aws)
    make_cluster(aws, subnets, project_tags(FUTURE), nodegroup=False, fargate=False)
    node = karpenter_node(aws, subnets[0], project_tags(expires=None))
    real = aws.eks.describe_cluster

    def old_cluster(**kwargs):
        result = real(**kwargs)
        result["cluster"]["createdAt"] = NOW - timedelta(hours=11)
        return result

    monkeypatch.setattr(aws.eks, "describe_cluster", old_cluster)
    report = reap(aws, now=lambda: NOW, seconds_left=lambda: 0, sleep=lambda s: None)
    reasons = {d["id"]: d["reason"] for d in report.deleted}
    assert reasons[CLUSTER] == "older than the 10 h cap"
    assert reasons[node] == f"cluster {CLUSTER} is being deleted"


def test_karpenter_nodes_and_controller_load_balancers_go_once_the_cluster_deletes(
    aws, monkeypatch
):
    _, subnets = network(aws)
    make_cluster(aws, subnets, project_tags(), nodegroup=False, fargate=False)
    git_tags = project_tags(expires=None)
    node = karpenter_node(aws, subnets[0], git_tags)
    alb = controller_alb(aws, subnets, git_tags)
    _set_cluster_status(aws, monkeypatch, "DELETING")

    report = run(aws)
    reasons = {d["id"]: d["reason"] for d in report.deleted}
    assert reasons[node] == f"expired at {PAST} (cluster {CLUSTER})"
    assert reasons[alb] == f"expired at {PAST} (cluster {CLUSTER})"


def test_nodes_of_a_cluster_still_within_its_expiry_are_left_alone(aws):
    _, subnets = network(aws)
    make_cluster(aws, subnets, project_tags(FUTURE))
    git_tags = project_tags(expires=None)
    karpenter_node(aws, subnets[0], git_tags)
    controller_alb(aws, subnets, git_tags)
    assert run(aws).quiet


def test_nodes_and_load_balancers_of_a_deleted_cluster_go(aws):
    _, subnets = network(aws)
    git_tags = project_tags(expires=None)
    node = karpenter_node(aws, subnets[0], git_tags)
    alb = controller_alb(aws, subnets, git_tags)
    report = run(aws)
    assert sorted(d["id"] for d in report.deleted) == sorted([node, alb])
    assert {d["reason"] for d in report.deleted} == {f"cluster {CLUSTER} no longer exists"}
    assert kinds(aws) == []


def test_untagged_nodes_of_a_project_cluster_are_reported_not_deleted(aws):
    # The reaper may only delete what carries the Project tag. If the
    # EC2NodeClass or the controller lost it, a person has to step in.
    _, subnets = network(aws)
    node = karpenter_node(aws, subnets[0], [])
    alb = controller_alb(aws, subnets, [])
    report = run(aws)
    assert report.deleted == []
    assert sorted(r["id"] for r in report.not_ours) == sorted([node, alb])
    assert "delete by hand" in report.summary()
    assert len(aws.ec2.describe_instances()["Reservations"]) == 1


def test_instances_of_other_clusters_are_ignored(aws):
    _, subnets = network(aws)
    karpenter_node(aws, subnets[0], [], cluster="someone-else")
    controller_alb(aws, subnets, [], cluster="someone-else")
    assert handler.existing(aws) == []


# --- RDS ---------------------------------------------------------------------


def test_a_db_instance_goes_without_a_final_snapshot(aws, monkeypatch):
    make_db(aws, project_tags())
    calls = []
    real = aws.rds.delete_db_instance

    def record(**kwargs):
        calls.append(kwargs)
        return real(**kwargs)

    monkeypatch.setattr(aws.rds, "delete_db_instance", record)
    report = run(aws)
    assert [d["kind"] for d in report.deleted] == ["db-instance"]
    assert calls == [
        {
            "DBInstanceIdentifier": "eksp-notes",
            "SkipFinalSnapshot": True,
            "DeleteAutomatedBackups": True,
        }
    ]
    assert aws.rds.describe_db_snapshots()["DBSnapshots"] == []


def test_a_protected_db_instance_is_reported(aws):
    make_db(aws, project_tags(), protected=True)
    report = reap(aws, now=lambda: NOW, seconds_left=lambda: 0, sleep=lambda s: None)
    assert report.deleted == []
    assert list(report.errors) == ["eksp-notes"]
    assert len(aws.rds.describe_db_instances()["DBInstances"]) == 1


# --- the Lambda entry point -------------------------------------------------------


class FakeContext:
    def get_remaining_time_in_millis(self):
        return 0


def test_handler_publishes_a_summary_only_when_something_happened(aws, monkeypatch):
    sns = boto3.client("sns")
    topic = sns.create_topic(Name="eksp-alerts")["TopicArn"]
    monkeypatch.setattr(handler, "TOPIC_ARN", topic)
    published = []
    monkeypatch.setattr(handler.boto3, "client", _recording_client(published))

    assert handler.handler({}, FakeContext())["deleted"] == []
    assert published == []

    make_db(aws, project_tags())
    result = handler.handler({}, FakeContext())
    assert len(result["deleted"]) == 1
    assert len(published) == 1
    assert published[0]["Subject"] == "eksp reaper: 1 deleted, 0 left"


def _recording_client(published):
    real = boto3.client

    def client(name, *args, **kwargs):
        c = real(name, *args, **kwargs)
        if name == "sns":
            original = c.publish

            def publish(**kw):
                published.append(kw)
                return original(**kw)

            c.publish = publish
        return c

    return client
