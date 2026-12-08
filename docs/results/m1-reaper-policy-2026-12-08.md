# M1: the reaper's delete permissions, IAM policy simulator, 8 December 2026

`aws iam simulate-principal-policy` against the deployed role `eksp-reaper`,
which includes its permissions boundary `eksp-workload-boundary`, at about
17:56 UTC. Each action was simulated on a resource ARN of the right type,
once with the context key `aws:ResourceTag/Project` set to this project's
tag and once to another project's. The simulator evaluates the policies; it
does not prove that each service sends the tag at request time, which only
a real delete shows.

| Action | Resource | `Project=aws-eks-platform` | `Project=aws-hub-spoke-network-lab` |
|---|---|---|---|
| `eks:DeleteCluster` | `cluster/eksp-x` | allowed | implicitDeny |
| `eks:DeleteNodegroup` | `nodegroup/eksp-x/system/uuid` | allowed | implicitDeny |
| `eks:DeleteFargateProfile` | `fargateprofile/eksp-x/karpenter/uuid` | allowed | implicitDeny |
| `rds:DeleteDBInstance` | `db:eksp-notes` | allowed | implicitDeny |
| `elasticloadbalancing:DeleteLoadBalancer` | `loadbalancer/app/k8s-x/abc` | allowed | implicitDeny |
| `ec2:TerminateInstances` | `instance/i-123` | allowed | implicitDeny |
| `ec2:ReleaseAddress` | `elastic-ip/eipalloc-1` | allowed | implicitDeny |
| `ec2:DeleteNatGateway` | `natgateway/nat-1` | allowed | implicitDeny |
| `eks:DescribeCluster` (a read, not conditioned) | `cluster/eksp-x` | allowed | allowed |
