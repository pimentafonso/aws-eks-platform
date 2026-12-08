# 0003. Terraform state, and a plan-only GitHub role

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

Terraform needs remote state that CI and my laptop share. Pull requests
should show a plan. Every apply creates billable resources, so none may
start from a merge. The repository is public, so anything a workflow posts
is public too.

## Decision

**State.** One S3 bucket, `<account-id>-eksp-tfstate`, created by
`scripts/bootstrap-state.sh`: versioned (old versions expire after 90 days),
SSE-S3, public access blocked, TLS-only policy, S3 native locking
(`use_lockfile`). The name holds the account ID, so it is passed at `init`
time and never committed. Keys: `account/` and `platform/`.

**One GitHub role, read only.** `eksp-github-plan` trusts pull requests from
this repository only, through GitHub's immutable OIDC subject
(`repo:owner@id/repo@id:pull_request`); the HA platform's first CI deploy was
refused until its roles used that form. It has `ReadOnlyAccess`, reads
state, and plans with `-lock=false`. It reads the account's existing GitHub
OIDC provider and never creates one. Guard rails deny it secrets,
parameters, object contents outside the state bucket, log events and every
Region but eu-west-1.

**Boundary.** Every role this project creates carries
`eksp-workload-boundary`, including the roles pods get through Pod Identity.

**Credentials.** Terraform and the scripts use the AWS profile directly and
refresh it themselves. Nothing exports short-lived credentials: in the
network lab, exported credentials expired ten minutes into an apply.

## Consequences

- CI cannot change AWS, including its own permissions.
- The HA platform's whole first deploy was timed from GitHub Actions. Here
  deploys are timed from my laptop, so the comparison uses per-component
  times (control plane, nodes, data tier) as well as the total, and says
  where each was measured.
- Pull requests from forks get no OIDC token and run lint and tests only.

## How it held up

To be filled in after M1.
