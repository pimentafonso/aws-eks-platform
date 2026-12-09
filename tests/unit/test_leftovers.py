"""Unit tests for scripts/leftovers.py, against moto."""

import importlib.util
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("leftovers", ROOT / "scripts" / "leftovers.py")
leftovers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(leftovers)

CLUSTER = "eksp-platform"


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"Project": "aws-eks-platform"}, True),
        ({"eks:eks-cluster-name": CLUSTER}, True),
        ({"elbv2.k8s.aws/cluster": CLUSTER}, True),
        ({f"kubernetes.io/cluster/{CLUSTER}": "owned"}, True),
        ({"cluster.k8s.amazonaws.com/name": CLUSTER}, True),
        ({"aws:eks:cluster-name": CLUSTER}, True),
        ({"eks:eks-cluster-name": "someone-else"}, False),
        ({"Project": "aws-hub-spoke-network-lab"}, False),
        ({}, False),
    ],
)
def test_what_ties_a_resource_to_the_cluster(tags, expected):
    assert leftovers._cluster_tagged(tags, CLUSTER) is expected


@pytest.fixture
def aws(monkeypatch):
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(key, "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-1")
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    with mock_aws():
        yield boto3.client("ec2", region_name="eu-west-1")


def _image(ec2):
    return ec2.describe_images(Owners=["amazon"])["Images"][0]["ImageId"]


def _tag_spec(kind, tags):
    return [{"ResourceType": kind, "Tags": [{"Key": k, "Value": v} for k, v in tags.items()]}]


def test_an_empty_account_has_nothing_left(aws):
    results = leftovers.Checker(CLUSTER).run()
    assert all(not items for _, items in results)


def test_karpenter_leftovers_are_found_without_the_project_tag(aws):
    karpenter = {"eks:eks-cluster-name": CLUSTER, "karpenter.sh/nodepool": "general"}
    aws.run_instances(
        ImageId=_image(aws),
        MinCount=1,
        MaxCount=1,
        InstanceType="t4g.small",
        TagSpecifications=_tag_spec("instance", karpenter),
    )
    aws.create_launch_template(
        LaunchTemplateName="karpenter.k8s.aws/123",
        LaunchTemplateData={"InstanceType": "t4g.small"},
        TagSpecifications=_tag_spec("launch-template", {"karpenter.k8s.aws/cluster": CLUSTER}),
    )
    checker = leftovers.Checker(CLUSTER)

    assert len(checker.instances()) == 1
    assert len(checker.karpenter_nodes()) == 1
    assert len(checker.launch_templates()) == 1


def test_the_system_node_is_not_a_karpenter_node(aws):
    aws.run_instances(
        ImageId=_image(aws),
        MinCount=1,
        MaxCount=1,
        InstanceType="t4g.small",
        TagSpecifications=_tag_spec(
            "instance", {"Project": "aws-eks-platform", "eks:cluster-name": CLUSTER}
        ),
    )
    checker = leftovers.Checker(CLUSTER)

    assert len(checker.instances()) == 1
    assert checker.karpenter_nodes() == []


def test_other_projects_are_not_leftovers(aws):
    aws.run_instances(
        ImageId=_image(aws),
        MinCount=1,
        MaxCount=1,
        InstanceType="t4g.micro",
        TagSpecifications=_tag_spec("instance", {"Project": "aws-hub-spoke-network-lab"}),
    )
    assert leftovers.Checker(CLUSTER).instances() == []


def test_the_check_fails_while_anything_is_left(aws, tmp_path):
    vpc = aws.create_vpc(CidrBlock="10.40.0.0/16")["Vpc"]["VpcId"]
    aws.create_tags(Resources=[vpc], Tags=[{"Key": "Project", "Value": "aws-eks-platform"}])

    assert leftovers.main(["check", "--save", str(tmp_path)]) == 1
    report = next(tmp_path.glob("m2-leftovers-*.md")).read_text(encoding="utf-8")
    assert vpc in report


class _Scripted:
    """A checker whose billable kinds follow a script, one step per call."""

    def __init__(self, steps):
        self.steps = steps
        self.step = 0

    def _at(self, kind):
        return self.steps[min(self.step, len(self.steps) - 1)].get(kind, [])

    def clusters(self):
        return self._at("clusters")

    def instances(self):
        return self._at("instances")

    def volumes(self):
        return self._at("volumes")

    def elastic_ips(self):
        return []

    def load_balancers(self):
        # The last kind asked each round: the next round reads the next step.
        found = self._at("load_balancers")
        self.step += 1
        return found


def test_watch_logs_each_change_until_nothing_billable_is_left():
    from datetime import UTC, datetime, timedelta

    expires = datetime(2026, 12, 9, 3, 0, tzinfo=UTC)
    times = iter(expires + timedelta(minutes=m) for m in range(-1, 10))
    checker = _Scripted(
        [
            {"clusters": ["eksp-platform (active)"], "instances": ["i-1 (running, a)"]},
            {"clusters": ["eksp-platform (deleting)"], "instances": ["i-1 (shutting-down, a)"]},
            {"clusters": ["eksp-platform (deleting)"]},
            {},
        ]
    )
    events, clear = leftovers.watch(checker, expires, 60, 3600, lambda: next(times), lambda _: None)

    assert clear == expires + timedelta(minutes=2)
    assert events == [
        "02:59:00 (-1:00) EKS cluster eksp-platform (active)",
        "02:59:00 (-1:00) Instance i-1 (running, a)",
        "03:00:00 (+0:00) EKS cluster eksp-platform (deleting)",
        "03:00:00 (+0:00) Instance i-1 (shutting-down, a)",
        "03:01:00 (+1:00) Instance i-1: gone",
        "03:02:00 (+2:00) EKS cluster eksp-platform: gone",
    ]
    assert "+2:00 after expiry" in leftovers.watch_report("eksp-platform", expires, events, clear)
