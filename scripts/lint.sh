#!/usr/bin/env bash
# Format-check, validate, lint and security-scan the Terraform, validate the
# Kubernetes manifests, scan the GitHub Actions workflows and lint the Python
# and shell code.
set -euo pipefail
cd "$(dirname "$0")/.."

# Run a linter if it is installed. Locally a missing tool is skipped with a
# warning; in CI it is an error, so nothing is skipped silently.
need() {
  if command -v "$1" >/dev/null 2>&1; then
    return 0
  elif [ "${CI:-}" = true ]; then
    echo "$1 not found" >&2
    exit 1
  else
    echo "$1 not found: skipping it" >&2
    return 1
  fi
}

if need terraform; then
  # A separate data directory, so linting never reuses (or needs credentials
  # for) a real backend set up by the deploy scripts.
  export TF_DATA_DIR=.terraform-lint
  terraform fmt -check -recursive -diff infra
  # Every directory with a versions.tf directly under infra/ is a root module.
  for root in infra/*/; do
    [ -f "$root/versions.tf" ] || continue
    terraform -chdir="$root" init -backend=false -input=false >/dev/null
    terraform -chdir="$root" validate
  done
fi

if need tflint; then
  tflint --init
  tflint --recursive --chdir=infra
fi

if need checkov; then
  if find infra -name '*.tf' | grep -q .; then
    checkov --quiet --framework terraform -d infra
  fi
  if find k8s -name '*.yaml' | grep -q .; then
    checkov --quiet --framework kubernetes -d k8s
  fi
  checkov --quiet --framework github_actions -d .github/workflows
fi

# Kubernetes manifests against the schemas of the cluster's version.
if find k8s -name '*.yaml' | grep -q . && need kubeconform; then
  kubeconform -strict -summary -ignore-missing-schemas \
    -kubernetes-version "${K8S_VERSION:-1.37.0}" k8s
fi

if need ruff; then
  ruff check .
  ruff format --check .
fi

if need shellcheck; then
  shellcheck -x scripts/*.sh
fi
