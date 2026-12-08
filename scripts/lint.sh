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
  checkov --quiet --framework github_actions -d .github/workflows
fi

# Kubernetes manifests: plain YAML under k8s/, plus every Helm chart under
# k8s/ rendered with the values the platform must set. Charts are rendered
# first because their templates are not valid YAML.
rendered=$(mktemp -d)
trap 'rm -rf "$rendered"' EXIT
while IFS= read -r file; do
  mkdir -p "$rendered/$(dirname "$file")"
  cp "$file" "$rendered/$file"
done < <(find k8s -name '*.yaml' -not -path '*/templates/*' -not -name Chart.yaml -not -name values.yaml)

lint_values=(--set clusterName=eksp-lint --set instanceProfile=eksp-lint --set securityGroupId=sg-0123456789abcdef0)
charts=$(find k8s -name Chart.yaml -exec dirname {} \;)
if [ -n "$charts" ] && need helm; then
  for chart in $charts; do
    helm lint --strict "$chart" "${lint_values[@]}"
    mkdir -p "$rendered/$chart"
    helm template lint "$chart" "${lint_values[@]}" >"$rendered/$chart/rendered.yaml"
  done
fi

if find "$rendered" -name '*.yaml' | grep -q .; then
  if need checkov; then
    checkov --quiet --framework kubernetes -d "$rendered"
  fi
  # Against the schemas of the cluster's version; Karpenter's custom
  # resources against the community CRD catalogue.
  if need kubeconform; then
    kubeconform -strict -summary \
      -schema-location default \
      -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json' \
      -kubernetes-version "${K8S_VERSION:-1.37.0}" "$rendered"
  fi
fi

if need ruff; then
  ruff check .
  ruff format --check .
fi

if need shellcheck; then
  shellcheck -x scripts/*.sh
fi
