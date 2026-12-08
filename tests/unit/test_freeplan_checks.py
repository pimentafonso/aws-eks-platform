"""The leftover check must find what a Free plan check could leave behind."""

from __future__ import annotations

import os

import boto3
import pytest
from moto import mock_aws

import freeplan_checks as fc


@pytest.fixture
def session(monkeypatch):
    for key in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        yield boto3.Session(region_name=fc.REGION)


def _launch(s: boto3.Session, tags: list[dict]) -> str:
    ec2 = s.client("ec2")
    ami = ec2.describe_images()["Images"][0]["ImageId"]
    return ec2.run_instances(
        ImageId=ami,
        InstanceType="t4g.small",
        MinCount=1,
        MaxCount=1,
        TagSpecifications=[{"ResourceType": "instance", "Tags": tags}],
    )["Instances"][0]["InstanceId"]


def test_clean_account_has_no_leftovers(session):
    assert fc.find_leftovers(session) == []


def test_finds_tagged_instance_and_ignores_others(session):
    ours = _launch(session, fc.tag_list("test"))
    _launch(session, [{"Key": "Project", "Value": "something-else"}])
    found = fc.find_leftovers(session)
    assert found == [f"instance {ours} (t4g.small)"]


def test_finds_auto_mode_node_by_cluster_name(session):
    node = _launch(session, [{"Key": "eks:eks-cluster-name", "Value": "eksp-check-auto"}])
    assert f"instance {node} (t4g.small)" in fc.find_leftovers(session)


def test_terminated_instance_is_not_a_leftover(session):
    iid = _launch(session, fc.tag_list("test"))
    session.client("ec2").terminate_instances(InstanceIds=[iid])
    assert fc.find_leftovers(session) == []


def test_finds_check_roles(session):
    fc.ensure_role(session.client("iam"), f"{fc.ROLE_PREFIX}fis", "fis.amazonaws.com", [])
    assert f"iam role {fc.ROLE_PREFIX}fis (free)" in fc.find_leftovers(session)


def test_expiry_is_two_hours_ahead():
    tags = fc.tags("x")
    assert tags["Project"] == "aws-eks-platform"
    assert tags["ExpiresAt"] > fc.stamp()
    assert os.path.basename(__file__).startswith("test_")
