"""M2 measurements on a running platform, with kubectl.

    python scripts/measure.py node-launch [--replicas N] [--save docs/results]
        Karpenter's time from pending pods to ready nodes: N pods that each
        need a node of their own, timed from the Kubernetes objects'
        timestamps (NodeClaim conditions, the node's Ready condition, the
        pods' conditions). Also records whether Spot was granted.
    python scripts/measure.py pods-per-node --label A|B|C [--save docs/results]
        Fills one Karpenter node with small pods pinned to it and counts how
        many run; records the node's capacity, allocatable resources and the
        VPC CNI's prefix delegation setting (docs/adr/0007).
    python scripts/measure.py cleanup
        Deletes the measurement namespace; Karpenter then removes empty nodes.

kubectl comes from $KUBECTL (default: kubectl) and must be within one minor
version of the cluster; $KUBECONFIG is set by scripts/platform.sh kubeconfig.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

KUBECTL = os.environ.get("KUBECTL", "kubectl")
NAMESPACE = "measure"
PAUSE = "public.ecr.aws/eks-distro/kubernetes/pause:3.10"


def kubectl(*args: str, stdin: str | None = None) -> str:
    # Arguments are fixed by this script, never from user input.
    result = subprocess.run(  # noqa: S603
        [KUBECTL, *args], input=stdin, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise SystemExit(f"kubectl {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def get(kind: str, *args: str) -> list[dict]:
    return json.loads(kubectl("get", kind, "-o", "json", *args))["items"]


def ts(value: str | None) -> datetime | None:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC) if value else None


def condition(obj: dict, kind: str) -> datetime | None:
    for c in obj.get("status", {}).get("conditions", []):
        if c["type"] == kind and c["status"] == "True":
            return ts(c.get("lastTransitionTime"))
    return None


def deployment(name: str, replicas: int, cpu: str, memory: str, selector: dict) -> str:
    return json.dumps(
        {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {"name": name, "namespace": NAMESPACE},
            "spec": {
                "replicas": replicas,
                "selector": {"matchLabels": {"app": name}},
                "template": {
                    "metadata": {"labels": {"app": name}},
                    "spec": {
                        "nodeSelector": selector,
                        "terminationGracePeriodSeconds": 0,
                        "containers": [
                            {
                                "name": "pause",
                                "image": PAUSE,
                                "resources": {"requests": {"cpu": cpu, "memory": memory}},
                                "securityContext": {
                                    "allowPrivilegeEscalation": False,
                                    "readOnlyRootFilesystem": True,
                                    "runAsNonRoot": True,
                                    "runAsUser": 65535,
                                },
                            }
                        ],
                    },
                },
            },
        }
    )


def ensure_namespace() -> None:
    manifest = kubectl("create", "namespace", NAMESPACE, "--dry-run=client", "-o", "yaml")
    kubectl("apply", "-f", "-", stdin=manifest)


def save(text: str, name: str, directory: Path | None) -> None:
    print(text)
    if directory:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"Saved {path}")


def secs(a: datetime | None, b: datetime | None) -> str:
    return f"{(b - a).total_seconds():.0f}" if a and b else "-"


def node_launch(replicas: int, timeout_s: int, directory: Path | None) -> int:
    """Each pod asks for 1 vCPU, so a t4g.small (about 1.9 allocatable) holds one."""
    ensure_namespace()
    before = {n["metadata"]["name"] for n in get("nodeclaims")}
    start = datetime.now(UTC).replace(microsecond=0)
    kubectl(
        "apply",
        "-f",
        "-",
        stdin=deployment("inflate", replicas, "1", "128Mi", {"eksp/role": "general"}),
    )
    deadline = time.monotonic() + timeout_s
    while True:
        pods = get("pods", "-n", NAMESPACE, "-l", "app=inflate")
        ready = [p for p in pods if condition(p, "Ready")]
        if len(ready) == replicas:
            break
        if time.monotonic() > deadline:
            print(f"Timed out with {len(ready)} of {replicas} pods ready.")
            break
        time.sleep(2)
    claims = [c for c in get("nodeclaims") if c["metadata"]["name"] not in before]
    nodes = {n["metadata"]["name"]: n for n in get("nodes")}

    rows = []
    for c in sorted(claims, key=lambda c: c["metadata"]["creationTimestamp"]):
        node = nodes.get(c.get("status", {}).get("nodeName", ""))
        labels = c["metadata"].get("labels", {})
        created = ts(c["metadata"]["creationTimestamp"])
        rows.append(
            "| {name} | {type} | {cap} | {zone} | {created} | {launched} | {registered} "
            "| {initialized} | {ready} |".format(
                name=c["metadata"]["name"],
                type=labels.get("node.kubernetes.io/instance-type", "-"),
                cap=labels.get("karpenter.sh/capacity-type", "-"),
                zone=labels.get("topology.kubernetes.io/zone", "-"),
                created=secs(start, created),
                launched=secs(start, condition(c, "Launched")),
                registered=secs(start, condition(c, "Registered")),
                initialized=secs(start, condition(c, "Initialized")),
                ready=secs(start, condition(node, "Ready") if node else None),
            )
        )
    pod_ready = [condition(p, "Ready") for p in pods]
    last_ready = max((t for t in pod_ready if t), default=None)
    text = "\n".join(
        [
            f"# Karpenter node launch, {start:%d %B %Y, %H:%M:%S} UTC",
            "",
            f"`python scripts/measure.py node-launch --replicas {replicas}`: a Deployment of "
            f"{replicas} pause pod(s), each requesting 1 vCPU and 128 MiB with "
            "`nodeSelector eksp/role=general`, so each needs a new `t4g.small`. Seconds "
            "from the Deployment's creation, from the objects' own timestamps (1 s "
            "resolution).",
            "",
            "| NodeClaim | Type | Capacity | Zone | Created | Launched | Registered "
            "| Initialized | Node Ready |",
            "|---|---|---|---|---|---|---|---|---|",
            *rows,
            "",
            f"Last pod Ready: **{secs(start, last_ready)} s** after the Deployment was created; "
            f"{sum(1 for t in pod_ready if t)} of {replicas} pods Ready.",
            "",
        ]
    )
    save(text, f"m2-node-launch-{start:%Y-%m-%dT%H%M%SZ}.md", directory)
    return 0 if last_ready and len(ready) == replicas else 1


def prefix_delegation() -> str:
    ds = json.loads(kubectl("get", "daemonset", "aws-node", "-n", "kube-system", "-o", "json"))
    for container in ds["spec"]["template"]["spec"]["containers"]:
        for env in container.get("env", []):
            if env["name"] == "ENABLE_PREFIX_DELEGATION":
                return env.get("value", "")
    return "unset"


def pods_per_node(label: str, settle_s: int, directory: Path | None) -> int:
    ensure_namespace()
    nodes = get("nodes", "-l", "eksp/role=general")
    if not nodes:
        raise SystemExit("No Karpenter node: run node-launch first.")
    node = max(nodes, key=lambda n: n["metadata"]["creationTimestamp"])
    name = node["metadata"]["name"]
    capacity, allocatable = node["status"]["capacity"], node["status"]["allocatable"]
    max_pods = int(capacity["pods"])
    start = datetime.now(UTC).replace(microsecond=0)
    kubectl(
        "apply",
        "-f",
        "-",
        stdin=deployment("density", max_pods + 5, "10m", "16Mi", {"kubernetes.io/hostname": name}),
    )
    time.sleep(settle_s)
    pods = get("pods", "-n", NAMESPACE, "-l", "app=density")
    running = sum(1 for p in pods if p["status"].get("phase") == "Running")
    pending = sum(1 for p in pods if p["status"].get("phase") == "Pending")
    on_node = get("pods", "--all-namespaces", "--field-selector", f"spec.nodeName={name}")
    others = sum(1 for p in on_node if p["metadata"].get("labels", {}).get("app") != "density")
    reasons = sorted(
        {
            c.get("message", "")[:140]
            for p in pods
            if p["status"].get("phase") == "Pending"
            for c in p["status"].get("conditions", [])
            if c["type"] == "PodScheduled" and c["status"] == "False"
        }
    )
    labels = node["metadata"].get("labels", {})
    text = "\n".join(
        [
            f"# Pods per node, setting {label}, {start:%d %B %Y, %H:%M:%S} UTC",
            "",
            f"`python scripts/measure.py pods-per-node --label {label}`: "
            f"{max_pods + 5} pause pods (10m CPU, 16 MiB each) pinned to one Karpenter "
            f"node, counted after {settle_s} s (docs/adr/0007).",
            "",
            "| | |",
            "|---|---|",
            f"| Node | `{name}` ({labels.get('node.kubernetes.io/instance-type')}, "
            f"{labels.get('karpenter.sh/capacity-type')}) |",
            f"| VPC CNI `ENABLE_PREFIX_DELEGATION` | {prefix_delegation()} |",
            f"| Pod capacity (kubelet maxPods) | {max_pods} |",
            f"| Memory: capacity / allocatable | {capacity['memory']} / {allocatable['memory']} |",
            f"| CPU: capacity / allocatable | {capacity['cpu']} / {allocatable['cpu']} |",
            f"| Other pods on the node (DaemonSets, inflate) | {others} |",
            f"| Measurement pods Running | **{running}** |",
            f"| Measurement pods Pending | {pending} |",
            f"| Total pods on the node | {others + running} |",
            "",
            *(
                ["Why the rest stayed Pending:", *[f"- {r}" for r in reasons], ""]
                if reasons
                else []
            ),
        ]
    )
    save(text, f"m2-pods-per-node-{label}-{start:%Y-%m-%dT%H%M%SZ}.md", directory)
    kubectl("delete", "deployment", "density", "-n", NAMESPACE, "--wait=true")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    launch = sub.add_parser("node-launch")
    launch.add_argument("--replicas", type=int, default=1)
    launch.add_argument("--timeout", type=int, default=600)
    density = sub.add_parser("pods-per-node")
    density.add_argument("--label", required=True)
    density.add_argument("--settle", type=int, default=120)
    sub.add_parser("cleanup")
    for p in (launch, density):
        p.add_argument("--save", type=Path)
    args = parser.parse_args(argv)

    if args.command == "node-launch":
        return node_launch(args.replicas, args.timeout, args.save)
    if args.command == "pods-per-node":
        return pods_per_node(args.label, args.settle, args.save)
    kubectl("delete", "namespace", NAMESPACE, "--ignore-not-found", "--wait=true")
    return 0


if __name__ == "__main__":
    sys.exit(main())
