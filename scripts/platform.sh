#!/usr/bin/env bash
# Deploy, extend, destroy or inspect the session-only platform.
#
#   bash scripts/platform.sh deploy [hours]  apply the platform, expiring in 1-10 hours (default 3),
#                                            then write the kubeconfig
#   bash scripts/platform.sh extend <hours>  move the expiry to <hours> from now (tags only)
#   bash scripts/platform.sh kubeconfig      write .kube/eksp-platform for kubectl
#   bash scripts/platform.sh status          billable project resources and their expiry, and the nodes
#   bash scripts/platform.sh destroy         delete load balancers, drain Karpenter, terraform destroy,
#                                            then the leftover check (docs/adr/0008)
#   bash scripts/platform.sh leftovers       the leftover check on its own, saved to docs/results/
#
# The TTL reaper deletes the platform's billable resources once the expiry has
# passed, or 10 hours after they were created, whichever comes first.
# Run with an administrator profile: AWS_PROFILE=<profile> bash scripts/platform.sh ...
# apply waits for "yes"; AUTO_APPROVE=true skips that, for a session already approved.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=scripts/lib.sh
source scripts/lib.sh

CLUSTER=${CLUSTER:-eksp-platform}
# Windows programs (aws.exe, kubectl.exe) read this, and lib.sh turns Git
# Bash's path conversion off, so give them C:/... rather than /c/... (which
# they took for C:\c\... in M2's first session).
KUBECONFIG=$PWD/.kube/$CLUSTER
if command -v cygpath >/dev/null 2>&1; then KUBECONFIG=$(cygpath -m "$KUBECONFIG"); fi
export KUBECONFIG
# kubectl must be within one minor version of the cluster (1.37); set KUBECTL
# to a binary that is.
KUBECTL=${KUBECTL:-kubectl}
LOGS=infra/platform/.build

usage() {
  sed -n '4,11p' "$0" | sed 's/^# \{0,1\}//' >&2
  exit 2
}

check_hours() {
  case "$1" in
    [1-9] | 10) ;;
    *) echo "Hours must be a whole number from 1 to 10, got '$1'." >&2; exit 2 ;;
  esac
}

# Only this address may reach the cluster's public API endpoint.
my_cidr() {
  local ip
  ip=$(curl -fsS https://checkip.amazonaws.com | tr -d '\r\n')
  echo "[\"$ip/32\"]"
}

stamp() { date -u +%H:%M:%S; }

# Run a step, print when it started and how long it took.
timed() {
  local label=$1 start
  shift
  start=$(date +%s)
  echo "[$(stamp)] $label..."
  "$@"
  echo "[$(stamp)] $label took $(($(date +%s) - start)) s."
}

apply() {
  local hours=$1 expires log
  check_hours "$hours"
  expires=$(hours_from_now "$hours")
  echo "Platform expires at $expires ($hours h from now)."
  mkdir -p "$LOGS"
  log="$LOGS/apply-$(date -u +%Y-%m-%dT%H%M%SZ).log"
  local approve=(-input=true)
  if [ "${AUTO_APPROVE:-false}" = true ]; then approve=(-input=false -auto-approve); fi
  tf_init platform
  # The log keeps Terraform's per-resource timings for docs/measurements.md.
  timed "terraform apply" terraform -chdir=infra/platform apply "${approve[@]}" \
    -var="expires_at=$expires" -var="api_allowed_cidrs=$(my_cidr)" 2>&1 | tee "$log"
  echo "Apply log: $log"
}

cluster_exists() {
  aws eks describe-cluster --name "$CLUSTER" >/dev/null 2>&1
}

kubeconfig() {
  mkdir -p .kube
  awsq eks update-kubeconfig --name "$CLUSTER" --kubeconfig "$KUBECONFIG" --alias "$CLUSTER" >/dev/null
  echo "kubeconfig: $KUBECONFIG"
}

# 1. Load balancers made by the Load Balancer Controller (M3 onwards).
delete_load_balancers() {
  "$KUBECTL" delete ingress --all --all-namespaces --wait=true --timeout=5m
  "$KUBECTL" get services --all-namespaces --no-headers \
    -o custom-columns=NS:.metadata.namespace,NAME:.metadata.name,TYPE:.spec.type |
    while read -r ns name type; do
      if [ "$type" = LoadBalancer ]; then
        "$KUBECTL" delete service -n "$ns" "$name" --wait=true --timeout=5m
      fi
    done
  run_python scripts/leftovers.py wait-load-balancers --cluster "$CLUSTER" --timeout 600
}

# 2. Karpenter's nodes, drained and terminated by Karpenter itself.
drain_karpenter() {
  if "$KUBECTL" get crd nodepools.karpenter.sh >/dev/null 2>&1; then
    "$KUBECTL" delete nodepools --all --wait=true --timeout=10m
    "$KUBECTL" wait --for=delete nodeclaims --all --timeout=10m
  fi
  run_python scripts/leftovers.py wait-nodes --cluster "$CLUSTER" --timeout 600
}

destroy() {
  local start
  start=$(date +%s)
  if cluster_exists; then
    kubeconfig
    timed "Deleting Services of type LoadBalancer and Ingresses" delete_load_balancers
    timed "Draining Karpenter" drain_karpenter
    tf_init platform
  else
    echo "Cluster $CLUSTER not found (the reaper may have deleted it): skipping the drain."
    tf_init platform
    # The Helm releases went with the cluster, and the Helm provider cannot
    # refresh them without one.
    local release
    for release in helm_release.karpenter_nodes helm_release.karpenter; do
      if terraform -chdir=infra/platform state list "$release" 2>/dev/null | grep -q .; then
        terraform -chdir=infra/platform state rm "$release"
      fi
    done
  fi
  # destroy still evaluates the variables; any valid expiry will do.
  timed "terraform destroy" terraform -chdir=infra/platform destroy -input=false -auto-approve \
    -var="expires_at=$(hours_from_now 1)" -var="api_allowed_cidrs=$(my_cidr)"
  echo "[$(stamp)] Destroy took $(($(date +%s) - start)) s in all."
  leftovers
}

leftovers() {
  echo "Checking for anything the platform left behind..."
  run_python scripts/leftovers.py check --cluster "$CLUSTER" --save docs/results
}

case "${1:-}" in
  deploy)
    apply "${2:-3}"
    kubeconfig
    "$KUBECTL" get nodes -o wide
    ;;
  extend)
    [ -n "${2:-}" ] || usage
    apply "$2"
    ;;
  kubeconfig) kubeconfig ;;
  status)
    run_python src/reaper/handler.py --list
    if cluster_exists; then
      kubeconfig >/dev/null
      "$KUBECTL" get nodes -L karpenter.sh/capacity-type,node.kubernetes.io/instance-type,eksp/role
    fi
    ;;
  destroy) destroy ;;
  leftovers) leftovers ;;
  *) usage ;;
esac
