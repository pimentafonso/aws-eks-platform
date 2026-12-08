#!/usr/bin/env bash
# Shared settings for the scripts. Sourced, not run.

# Used by the scripts that source this file.
# shellcheck disable=SC2034
REGION=${AWS_REGION:-eu-west-1}
PROJECT=aws-eks-platform
PROJECT_PREFIX=eksp
export AWS_REGION=$REGION AWS_DEFAULT_REGION=$REGION
# Git Bash rewrites arguments that look like paths (/aws/eks became C:/...),
# which broke a CLI call in the M0 checks.
export MSYS_NO_PATHCONV=1

# The Windows AWS CLI ends text output with CRLF, and Bash keeps the CR
# (it broke a Route 53 change batch in aws-ha-web-platform). Every call
# through this wrapper has it stripped.
awsq() {
  aws "$@" | tr -d '\r'
}

account_id() {
  awsq sts get-caller-identity --query Account --output text
}

# The bucket name holds the account ID, so it is worked out at run time and
# never committed.
state_bucket() {
  echo "$(account_id)-${PROJECT_PREFIX}-tfstate"
}

# terraform init for a root module under infra/, against the state bucket.
tf_init() {
  local dir=$1
  terraform -chdir="infra/$dir" init -input=false -reconfigure \
    -backend-config="bucket=$(state_bucket)" >/dev/null
}

# An RFC 3339 UTC time this many hours from now (GNU date, as in Git Bash).
hours_from_now() {
  date -u -d "+$1 hours" +%Y-%m-%dT%H:%M:%SZ
}

# Run Python from the virtualenv if there is one. boto3 reads an `aws login`
# profile itself with botocore[crt] and refreshes it. Nothing here exports
# credentials: exported ones expired partway through a Terraform apply in
# aws-hub-spoke-network-lab.
run_python() {
  local python=python3
  if [ -x .venv/Scripts/python ]; then
    python=.venv/Scripts/python
  elif [ -x .venv/bin/python ]; then
    python=.venv/bin/python
  fi
  "$python" "$@"
}
