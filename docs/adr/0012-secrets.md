# 0012. Secrets: the CSI driver with the AWS provider, through Pod Identity

- **Status:** Proposed
- **Date:** 2026-12-19

## Context

Two secrets exist in M3:

| Secret | Made by | Read by |
|---|---|---|
| RDS master password | RDS (`manage_master_user_password`) | the migration job |
| Valkey AUTH token | Terraform | the app |

The app needs no database password: it uses IAM authentication
([ADR 0011](0011-data.md)). The `X-Origin-Verify` value goes straight from
Terraform to the ALB and CloudFront and is not stored in Secrets Manager
([ADR 0010](0010-ingress.md)).

The ways to deliver them to pods:

1. **Secrets Store CSI driver with the AWS provider (ASCP).** Mounts the
   secret as a file, optionally syncs it to a Kubernetes Secret. The
   provider supports Pod Identity with `usePodIdentity: "true"`.
2. **External Secrets Operator.** A controller with one AWS identity that
   copies secrets into Kubernetes Secrets for everyone.
3. **The app calls Secrets Manager itself.** Needs code in the app that
   the ECS baseline does not have.

With the CSI driver, each pod reads with its own identity, so access is
per workload. With External Secrets, the operator's role can read every
secret it might sync.

RDS deletes the managed secret with the instance: "If you delete a DB
instance that manages a secret in Secrets Manager, the secret and its
associated metadata are also deleted"
([RDS and Secrets Manager](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/rds-secrets-manager.html)).
The page does not say whether a recovery window applies. `DeleteSecret`
accepts `aws:ResourceTag/${TagKey}` and `ForceDeleteWithoutRecovery`
([Secrets Manager actions](https://docs.aws.amazon.com/service-authorization/latest/reference/list_awssecretsmanager.html)).

## Decision

**The CSI driver with ASCP**, ASCP chart 4.0.0, which installs the CSI
driver as a dependency, through Argo CD. Secret rotation polling off.

- A `SecretProviderClass` per workload, with `usePodIdentity: "true"`, and
  `secretObjects` to sync the value into a Kubernetes Secret, which the
  pod reads as an environment variable (the app reads its config from the
  environment).
- **The app** gets the AUTH token as `REDIS_PASSWORD`. Its Pod Identity
  role allows `secretsmanager:GetSecretValue` on that one secret, and
  `rds-db:connect` as `notes_app`.
- **The migration job**, an Argo CD `PreSync` hook, gets the master secret.
  Its role allows `GetSecretValue` on that secret's ARN, which Terraform
  passes from the instance's `master_user_secret`. It creates `notes_app`
  and runs the migrations, and the app runs with `MIGRATE_ON_START=false`.

**Deletion.**

- The AUTH token's secret is created with `recovery_window_in_days = 0`,
  so `terraform destroy` deletes it at once.
- The RDS secret goes with the instance. The first session records
  whether it is pending deletion afterwards.
- The reaper gets a `secret` kind: secrets tagged `Project` whose
  `ExpiresAt` has passed are deleted with `ForceDeleteWithoutRecovery`,
  after their RDS instance or cluster, if any, is gone. Moto tests cover
  it.
- The leftover check lists secrets tagged `Project`, including those
  pending deletion.

## Consequences

- Two DaemonSets on every node (the driver and the provider), each with a
  small memory request. Measured against the headroom in
  [ADR 0004](0004-free-plan-refusals.md).
- A secret synced to a Kubernetes Secret sits in etcd, which EKS encrypts
  at rest. Mounting it only as a file would avoid that, at the cost of
  changing how the app reads its config.
- A pod that can't mount its secret doesn't start; Argo CD reports it as
  degraded.
- $0.40 a secret a month, prorated: about $0.001 an hour for both.

## How it held up

To be filled in after the M3 sessions.
