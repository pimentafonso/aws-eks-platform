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
