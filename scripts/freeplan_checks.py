"""Free plan checks: what this account lets EKS, EC2, Spot and FIS do.

Each check is the smallest test that answers one question, and records the
exact answer AWS gives, refusal or not, in a Markdown report:

    python scripts/freeplan_checks.py facts                  read-only, free
    python scripts/freeplan_checks.py instance t4g.small     launch, then terminate at once
    python scripts/freeplan_checks.py instance t4g.small --spot
    python scripts/freeplan_checks.py fis                    a 1-minute wait action
    python scripts/freeplan_checks.py eks-create NAME [--auto-mode]
    python scripts/freeplan_checks.py eks-delete NAME
    python scripts/freeplan_checks.py cleanup                the IAM roles the checks created
    python scripts/freeplan_checks.py leftovers              exit 1 if anything is left

--save DIR appends to DIR/m0-freeplan-checks-<date>.md. Every resource carries
Project=aws-eks-platform and an ExpiresAt two hours ahead. Run with the AWS
profile set (AWS_PROFILE); nothing here exports credentials.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import ClientError

PROJECT = "aws-eks-platform"
REGION = "eu-west-1"
ROLE_PREFIX = "eksp-freeplan-"
AMI_PARAMETER = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
TTL = timedelta(hours=2)


def now() -> datetime:
    return datetime.now(UTC)


def stamp(t: datetime | None = None) -> str:
    return (t or now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def tags(purpose: str) -> dict[str, str]:
    return {"Project": PROJECT, "ExpiresAt": stamp(now() + TTL), "Purpose": purpose}


def tag_list(purpose: str) -> list[dict[str, str]]:
    return [{"Key": k, "Value": v} for k, v in tags(purpose).items()]


@dataclass
class Report:
    """Markdown written to stdout and, with --save, appended to a dated file."""

    path: Path | None

    def write(self, text: str = "") -> None:
        print(text)
        if self.path:
            with self.path.open("a", encoding="utf-8", newline="\n") as f:
                f.write(text + "\n")

    def heading(self, title: str) -> None:
        self.write(f"\n## {title}\n\nStarted {stamp()}.\n")

    def outcome(self, what: str, error: ClientError | None) -> None:
        if error is None:
            self.write(f"- **{what}: accepted.**")
        else:
            e = error.response.get("Error", {})
            self.write(f"- **{what}: refused.** `{e.get('Code')}`:\n\n  > {e.get('Message')}\n")


def attempt(call: Callable[[], Any]) -> tuple[Any, ClientError | None]:
    try:
        return call(), None
    except ClientError as e:
        return None, e


def wait_for(
    probe: Callable[[], str], done: set[str], timeout_s: int, every_s: int = 10
) -> tuple[str, float]:
    start = time.monotonic()
    state = probe()
    while state not in done and time.monotonic() - start < timeout_s:
        time.sleep(every_s)
        state = probe()
    return state, time.monotonic() - start


# --- facts ---------------------------------------------------------------------


def facts(s: boto3.Session, r: Report) -> None:
    r.heading("Account facts (read-only)")
    plan = s.client("freetier", region_name="us-east-1").get_account_plan_state()
    credits = plan["accountPlanRemainingCredits"]
    r.write(f"- Plan: {plan['accountPlanType']}, {plan['accountPlanStatus']}.")
    r.write(f"- Credits remaining: {credits['amount']:.2f} {credits['unit']}.")
    r.write(f"- Plan ends: {plan['accountPlanExpirationDate']:%Y-%m-%d %H:%M} UTC.")

    ec2 = s.client("ec2")
    r.write("\nFree Tier eligible instance types in eu-west-1:\n")
    r.write("| Type | Architecture | vCPUs | Memory (MiB) | Max ENIs | IPv4 per ENI |")
    r.write("|---|---|---|---|---|---|")
    pages = ec2.get_paginator("describe_instance_types").paginate(
        Filters=[{"Name": "free-tier-eligible", "Values": ["true"]}]
    )
    rows = sorted((t for p in pages for t in p["InstanceTypes"]), key=lambda t: t["InstanceType"])
    for t in rows:
        n = t["NetworkInfo"]
        r.write(
            f"| {t['InstanceType']} | {', '.join(t['ProcessorInfo']['SupportedArchitectures'])}"
            f" | {t['VCpuInfo']['DefaultVCpus']} | {t['MemoryInfo']['SizeInMiB']}"
            f" | {n['MaximumNetworkInterfaces']} | {n['Ipv4AddressesPerInterface']} |"
        )

    r.write("\nEKS versions:\n")
    r.write("| Version | Status | Default | End of standard support |")
    r.write("|---|---|---|---|")
    for v in s.client("eks").describe_cluster_versions()["clusterVersions"]:
        r.write(
            f"| {v['clusterVersion']} | {v['versionStatus']} | {v.get('defaultVersion')}"
            f" | {v.get('endOfStandardSupportDate', '')} |"
        )

    quotas = s.client("service-quotas")
    r.write("")
    for code in ("L-34B43A08", "L-1216C47A"):
        q = quotas.get_service_quota(ServiceCode="ec2", QuotaCode=code)["Quota"]
        r.write(f"- Quota {q['QuotaName']}: {q['Value']:g} vCPUs.")

    subnets = default_subnets(ec2)
    r.write(f"- Default VPC subnets: {len(subnets)}, in {len({z for _, z in subnets})} AZs.")


def default_subnets(ec2: Any) -> list[tuple[str, str]]:
    vpcs = ec2.describe_vpcs(Filters=[{"Name": "is-default", "Values": ["true"]}])["Vpcs"]
    if not vpcs:
        return []
    subnets = ec2.describe_subnets(
        Filters=[
            {"Name": "vpc-id", "Values": [vpcs[0]["VpcId"]]},
            {"Name": "default-for-az", "Values": ["true"]},
        ]
    )["Subnets"]
    return sorted((sn["SubnetId"], sn["AvailabilityZone"]) for sn in subnets)


# --- EC2 instances and Spot ----------------------------------------------------


def instance(s: boto3.Session, r: Report, instance_type: str, spot: bool) -> None:
    what = f"{instance_type} {'Spot' if spot else 'On-Demand'} instance"
    r.heading(f"Launch a {what}")
    ec2 = s.client("ec2")
    ami = s.client("ssm").get_parameter(Name=AMI_PARAMETER)["Parameter"]["Value"]
    subnet = default_subnets(ec2)[0][0]
    request: dict[str, Any] = {
        "ImageId": ami,
        "InstanceType": instance_type,
        "MinCount": 1,
        "MaxCount": 1,
        # No public IPv4 address ($0.005/hour) and no inbound access.
        "NetworkInterfaces": [
            {"DeviceIndex": 0, "SubnetId": subnet, "AssociatePublicIpAddress": False}
        ],
        "MetadataOptions": {"HttpTokens": "required"},
        "TagSpecifications": [
            {"ResourceType": t, "Tags": tag_list(f"freeplan-check {instance_type}")}
            for t in ("instance", "volume")
        ],
    }
    if spot:
        request["InstanceMarketOptions"] = {
            "MarketType": "spot",
            "SpotOptions": {"SpotInstanceType": "one-time"},
        }
    r.write(f"- AMI: Amazon Linux 2023 arm64, `{ami}` (from `{AMI_PARAMETER}`).")
    result, error = attempt(lambda: ec2.run_instances(**request))
    r.outcome(what, error)
    if error:
        return

    iid = result["Instances"][0]["InstanceId"]

    def state() -> str:
        i = ec2.describe_instances(InstanceIds=[iid])["Reservations"][0]["Instances"][0]
        return i["State"]["Name"]

    reached, secs = wait_for(state, {"running", "terminated", "shutting-down"}, 300, 5)
    detail = ec2.describe_instances(InstanceIds=[iid])["Reservations"][0]["Instances"][0]
    reason = detail.get("StateReason", {}).get("Message", "")
    r.write(f"- `{iid}` reached `{reached}` after {secs:.0f} s. {reason}".rstrip())
    if spot:
        r.write(f"- Lifecycle: `{detail.get('InstanceLifecycle', 'on-demand')}`.")
    ec2.terminate_instances(InstanceIds=[iid])
    final, secs = wait_for(state, {"terminated"}, 600, 10)
    r.write(f"- Terminated at once; `{final}` after {secs:.0f} s, at {stamp()}.")


# --- Fault Injection Service ---------------------------------------------------


def ensure_role(iam: Any, name: str, service: str, policies: list[str]) -> str:
    trust = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Principal": {"Service": service},
                "Action": ["sts:AssumeRole", "sts:TagSession"],
            }
        ],
    }
    try:
        arn = iam.get_role(RoleName=name)["Role"]["Arn"]
    except iam.exceptions.NoSuchEntityException:
        arn = iam.create_role(
            RoleName=name,
            AssumeRolePolicyDocument=json.dumps(trust),
            Tags=tag_list("freeplan-check"),
        )["Role"]["Arn"]
    for p in policies:
        iam.attach_role_policy(RoleName=name, PolicyArn=f"arn:aws:iam::aws:policy/{p}")
    return arn


def fis(s: boto3.Session, r: Report) -> None:
    r.heading("Fault Injection Service: one 1-minute wait action")
    iam, client = s.client("iam"), s.client("fis")
    # A wait action touches nothing, so the role needs no permissions.
    role = ensure_role(iam, f"{ROLE_PREFIX}fis", "fis.amazonaws.com", [])
    time.sleep(10)  # IAM is eventually consistent
    template, error = attempt(
        lambda: client.create_experiment_template(
            description="Free plan check: wait 1 minute, touch nothing",
            roleArn=role,
            stopConditions=[{"source": "none"}],
            actions={"wait": {"actionId": "aws:fis:wait", "parameters": {"duration": "PT1M"}}},
            targets={},
            tags=tags("freeplan-check fis"),
        )
    )
    r.outcome("Create an experiment template", error)
    if error:
        return
    tid = template["experimentTemplate"]["id"]
    try:
        experiment, error = attempt(
            lambda: client.start_experiment(
                experimentTemplateId=tid, tags=tags("freeplan-check fis")
            )
        )
        r.outcome("Start the experiment", error)
        if experiment:
            eid = experiment["experiment"]["id"]

            def status() -> str:
                return client.get_experiment(id=eid)["experiment"]["state"]["status"]

            final, secs = wait_for(status, {"completed", "stopped", "failed"}, 300, 10)
            reason = client.get_experiment(id=eid)["experiment"]["state"].get("reason", "")
            r.write(f"- Experiment `{final}` after {secs:.0f} s. {reason}".rstrip())
    finally:
        client.delete_experiment_template(id=tid)
        r.write("- Template deleted.")


# --- EKS -----------------------------------------------------------------------

CLUSTER_POLICIES = ["AmazonEKSClusterPolicy"]
AUTO_MODE_POLICIES = [
    "AmazonEKSClusterPolicy",
    "AmazonEKSComputePolicy",
    "AmazonEKSBlockStoragePolicy",
    "AmazonEKSLoadBalancingPolicy",
    "AmazonEKSNetworkingPolicy",
]
NODE_POLICIES = ["AmazonEKSWorkerNodeMinimalPolicy", "AmazonEC2ContainerRegistryPullOnly"]


def eks_create(s: boto3.Session, r: Report, name: str, auto_mode: bool) -> None:
    kind = "EKS Auto Mode cluster" if auto_mode else "EKS cluster (standard)"
    r.heading(f"Create an {kind}, `{name}`")
    iam, eks, ec2 = s.client("iam"), s.client("eks"), s.client("ec2")
    cluster_role = ensure_role(
        iam,
        f"{ROLE_PREFIX}cluster",
        "eks.amazonaws.com",
        AUTO_MODE_POLICIES if auto_mode else CLUSTER_POLICIES,
    )
    request: dict[str, Any] = {
        "name": name,
        "roleArn": cluster_role,
        "resourcesVpcConfig": {
            # Two AZs, public endpoint only for the check; no nodes join here
            # unless Auto Mode launches one.
            "subnetIds": [sn for sn, _ in default_subnets(ec2)[:2]],
            "endpointPublicAccess": True,
            "endpointPrivateAccess": True,
        },
        "accessConfig": {
            "authenticationMode": "API",
            "bootstrapClusterCreatorAdminPermissions": True,
        },
        "tags": tags(f"freeplan-check {name}"),
    }
    if auto_mode:
        node_role = ensure_role(iam, f"{ROLE_PREFIX}node", "ec2.amazonaws.com", NODE_POLICIES)
        request["computeConfig"] = {
            "enabled": True,
            "nodePools": ["system"],
            "nodeRoleArn": node_role,
        }
        request["kubernetesNetworkConfig"] = {"elasticLoadBalancing": {"enabled": True}}
        request["storageConfig"] = {"blockStorage": {"enabled": True}}
        # Auto Mode needs the bootstrapping off: it manages the core add-ons.
        request["bootstrapSelfManagedAddons"] = False
    time.sleep(10)  # IAM is eventually consistent
    started = now()
    _, error = attempt(lambda: eks.create_cluster(**request))
    r.outcome(f"CreateCluster ({kind})", error)
    if error:
        return

    def status() -> str:
        return eks.describe_cluster(name=name)["cluster"]["status"]

    final, secs = wait_for(status, {"ACTIVE", "FAILED"}, 1800, 15)
    c = eks.describe_cluster(name=name)["cluster"]
    r.write(
        f"- `{final}` after {secs:.0f} s (requested {stamp(started)}). "
        f"Kubernetes {c['version']}, platform {c.get('platformVersion')}."
    )
    for issue in c.get("health", {}).get("issues", []):
        r.write(f"- Health issue `{issue.get('code')}`: {issue.get('message')}")


def eks_delete(s: boto3.Session, r: Report, name: str) -> None:
    r.heading(f"Delete EKS cluster `{name}`")
    eks = s.client("eks")
    _, error = attempt(lambda: eks.delete_cluster(name=name))
    if error:
        r.outcome("DeleteCluster", error)
        return

    def status() -> str:
        try:
            return eks.describe_cluster(name=name)["cluster"]["status"]
        except eks.exceptions.ResourceNotFoundException:
            return "GONE"

    final, secs = wait_for(status, {"GONE", "FAILED"}, 1800, 15)
    r.write(f"- `{final}` after {secs:.0f} s, at {stamp()}.")


# --- cleanup and leftovers ----------------------------------------------------


def cleanup(s: boto3.Session, r: Report) -> None:
    r.heading("Remove the checks' IAM roles")
    iam = s.client("iam")
    for page in iam.get_paginator("list_roles").paginate():
        for role in page["Roles"]:
            name = role["RoleName"]
            if not name.startswith(ROLE_PREFIX):
                continue
            for p in iam.list_attached_role_policies(RoleName=name)["AttachedPolicies"]:
                iam.detach_role_policy(RoleName=name, PolicyArn=p["PolicyArn"])
            iam.delete_role(RoleName=name)
            r.write(f"- Deleted role `{name}`.")


def _ours(tag_items: list[dict] | dict | None) -> bool:
    if isinstance(tag_items, dict):
        return tag_items.get("Project") == PROJECT
    return any(t.get("Key") == "Project" and t.get("Value") == PROJECT for t in tag_items or [])


def find_leftovers(s: boto3.Session) -> list[str]:
    """Every resource the checks could leave, billable or blocking, by tag and by name."""
    found: list[str] = []
    ec2, eks = s.client("ec2"), s.client("eks")

    for page in ec2.get_paginator("describe_instances").paginate(
        Filters=[{"Name": "instance-state-name", "Values": ["pending", "running", "stopping"]}]
    ):
        for res in page["Reservations"]:
            for i in res["Instances"]:
                tag_map = {t["Key"]: t["Value"] for t in i.get("Tags", [])}
                # Auto Mode nodes carry the cluster's name, not necessarily our tag.
                if _ours(tag_map) or tag_map.get("eks:eks-cluster-name", "").startswith("eksp"):
                    found.append(f"instance {i['InstanceId']} ({i['InstanceType']})")

    for name in eks.list_clusters()["clusters"]:
        if name.startswith("eksp") or _ours(eks.describe_cluster(name=name)["cluster"]["tags"]):
            found.append(f"eks cluster {name}")

    for v in ec2.describe_volumes(Filters=[{"Name": "tag:Project", "Values": [PROJECT]}])[
        "Volumes"
    ]:
        found.append(f"volume {v['VolumeId']} ({v['State']})")

    for eni in ec2.describe_network_interfaces(
        Filters=[{"Name": "description", "Values": ["*EKS*", "*eks*"]}]
    )["NetworkInterfaces"]:
        found.append(f"network interface {eni['NetworkInterfaceId']} ({eni['Description']})")

    for sg in ec2.describe_security_groups(
        Filters=[{"Name": "group-name", "Values": ["eks-cluster-sg-eksp*"]}]
    )["SecurityGroups"]:
        found.append(f"security group {sg['GroupId']} ({sg['GroupName']})")

    for lt in ec2.describe_launch_templates(Filters=[{"Name": "tag:Project", "Values": [PROJECT]}])[
        "LaunchTemplates"
    ]:
        found.append(f"launch template {lt['LaunchTemplateId']}")

    try:
        fis_client = s.client("fis")
        for t in fis_client.list_experiment_templates()["experimentTemplates"]:
            if _ours(t.get("tags")):
                found.append(f"fis template {t['id']}")
        for x in fis_client.list_experiments()["experiments"]:
            running = x["state"]["status"] in {"pending", "initiating", "running"}
            if _ours(x.get("tags")) and running:
                found.append(f"fis experiment {x['id']} ({x['state']['status']})")
    except ClientError:
        pass  # FIS may refuse even list calls on this plan; nothing could run then

    logs = s.client("logs")
    for g in logs.describe_log_groups(logGroupNamePrefix="/aws/eks/eksp")["logGroups"]:
        found.append(f"log group {g['logGroupName']}")

    iam = s.client("iam")
    for page in iam.get_paginator("list_roles").paginate():
        found += [
            f"iam role {x['RoleName']} (free)"
            for x in page["Roles"]
            if x["RoleName"].startswith(ROLE_PREFIX)
        ]
    return found


def leftovers(s: boto3.Session, r: Report) -> int:
    r.heading("Leftover check")
    found = find_leftovers(s)
    for item in found:
        r.write(f"- {item}")
    r.write(f"\n{len(found)} resource(s) left, checked at {stamp()}.")
    return 1 if found else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--save", type=Path, help="append the report to a file in this directory")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("facts")
    p = sub.add_parser("instance")
    p.add_argument("type")
    p.add_argument("--spot", action="store_true")
    sub.add_parser("fis")
    p = sub.add_parser("eks-create")
    p.add_argument("name")
    p.add_argument("--auto-mode", action="store_true")
    p = sub.add_parser("eks-delete")
    p.add_argument("name")
    sub.add_parser("cleanup")
    sub.add_parser("leftovers")
    args = parser.parse_args(argv)

    path = None
    if args.save:
        args.save.mkdir(parents=True, exist_ok=True)
        path = args.save / f"m0-freeplan-checks-{now():%Y-%m-%d}.md"
        if not path.exists():
            path.write_text(
                "# Free plan checks\n\nRaw output of `scripts/freeplan_checks.py`, "
                "eu-west-1, account on the AWS Free plan.\n",
                encoding="utf-8",
                newline="\n",
            )
    r = Report(path)
    s = boto3.Session(region_name=REGION)

    match args.command:
        case "facts":
            facts(s, r)
        case "instance":
            instance(s, r, args.type, args.spot)
        case "fis":
            fis(s, r)
        case "eks-create":
            if not args.name.startswith("eksp"):
                parser.error("cluster names start with eksp, so the leftover check finds them")
            eks_create(s, r, args.name, args.auto_mode)
        case "eks-delete":
            eks_delete(s, r, args.name)
        case "cleanup":
            cleanup(s, r)
        case "leftovers":
            return leftovers(s, r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
