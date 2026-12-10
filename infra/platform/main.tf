# -----------------------------------------------------------------------------
# The session-only platform: VPC, EKS and Karpenter. Applied from a laptop
# with scripts/platform.sh, which passes the session's expiry; destroyed at
# the end of every session (docs/adr/0001, 0002, 0008).
# -----------------------------------------------------------------------------

# Made by infra/account; read here so the platform cannot be applied without it.
data "aws_iam_policy" "boundary" {
  name = "eksp-workload-boundary"
}

module "network" {
  source = "../modules/network"

  name   = var.cluster_name
  egress = var.egress
}

module "cluster" {
  source = "../modules/cluster"

  name               = var.cluster_name
  kubernetes_version = var.kubernetes_version
  project_tag        = var.project_tag
  boundary_arn       = data.aws_iam_policy.boundary.arn
  private_subnet_ids = module.network.private_subnet_ids
  egress_ready       = module.network.egress_ready
  api_allowed_cidrs  = var.api_allowed_cidrs
  enabled_log_types  = var.enabled_log_types
  prefix_delegation  = var.prefix_delegation
  system_max_pods    = var.system_max_pods
}

# -----------------------------------------------------------------------------
# Karpenter. Installed by Terraform in M2 because Argo CD arrives in M3
# (docs/adr/0001, How it held up). The node chart moves to Argo CD in M3.
# -----------------------------------------------------------------------------

resource "helm_release" "karpenter" {
  name       = "karpenter"
  namespace  = "kube-system"
  repository = "oci://public.ecr.aws/karpenter"
  chart      = "karpenter"
  version    = var.karpenter_version
  wait       = true
  timeout    = 600

  values = [yamlencode({
    settings = {
      clusterName       = module.cluster.name
      interruptionQueue = module.cluster.interruption_queue
    }
    # One system node, so one replica (docs/adr/0006).
    replicas     = 1
    nodeSelector = { "kubernetes.io/os" = "linux", "eksp/role" = "system" }
    controller = {
      resources = {
        requests = { cpu = "100m", memory = "256Mi" }
        limits   = { memory = "512Mi" }
      }
    }
  })]

  # The network too, so that destroy removes the releases before the routes:
  # Karpenter needs egress to AWS's APIs to finish the EC2NodeClass's
  # finalizer. Without this, M2's first destroy removed the public route in
  # parallel and the uninstall timed out (docs/adr/0008, How it held up).
  depends_on = [module.cluster, module.network]
}

resource "helm_release" "karpenter_nodes" {
  name      = "karpenter-nodes"
  namespace = "kube-system"
  chart     = "${path.module}/../../k8s/platform/karpenter-nodes"

  values = [yamlencode({
    clusterName     = module.cluster.name
    instanceProfile = module.cluster.karpenter_instance_profile
    securityGroupId = module.cluster.cluster_security_group_id
    projectTag      = var.project_tag
    instanceTypes   = var.node_instance_types
    maxPods         = var.node_max_pods
  })]

  # Destroyed before the controller, which has to be running to remove the
  # EC2NodeClass's finalizer (docs/adr/0008).
  depends_on = [helm_release.karpenter]
}
