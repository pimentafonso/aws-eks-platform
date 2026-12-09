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

**M1, 8 December 2026.** `bootstrap-state.sh` created the bucket in 19 s,
and `account.sh apply` created the 17 account resources in 30 s from my
laptop, with the profile refreshing its own credentials. The plan role was
then used for real on pull request #2: GitHub's OIDC token with the
immutable subject was accepted, Terraform read the state with `-lock=false`,
and the plan reported **no changes**. That means the plan role can read
everything the account root refreshes despite the guard rails, the alert
address in the repository secret matches the one applied, and the reaper's
zip hashes the same on Windows and on the Linux runner. The comment on the
pull request listed no addresses or values, only "No changes".

**M2, 8 December 2026.** The plan workflow now runs a matrix of `account`
and `platform`. With no platform state, the platform plan reported **56 to
add** under the plan role: it read the boundary policy, the add-on versions
EKS offers and the availability zones through the same
guard rails, without an access error. The Helm provider needs no cluster to
plan. The platform plan uses a documentation address
(`192.0.2.1/32`) for the API allow list and an expiry one hour ahead, so it
shows the shape of the change, not values anyone could deploy by mistake.
RDS is not part of M2; its reads are tested in M3.
