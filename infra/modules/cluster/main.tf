# -----------------------------------------------------------------------------
# EKS cluster with access entries (no aws-auth ConfigMap) and Pod Identity,
# the managed add-ons, a one-node system node group for Karpenter's
# controller and CoreDNS, and Karpenter's interruption queue
# (docs/adr/0006, 0007).
# -----------------------------------------------------------------------------

resource "aws_eks_cluster" "this" {
  #checkov:skip=CKV_AWS_58:Secrets are encrypted with EKS's default AWS owned key; a customer managed key costs $1 a month and outlives the session.
  #checkov:skip=CKV_AWS_37:Control plane logs are a variable, off by default (docs/adr/0013 decides observability).
  #checkov:skip=CKV_AWS_39:The public endpoint lets scripts/platform.sh reach the cluster from a laptop; it is limited to the operator's address.
  #checkov:skip=CKV_AWS_38:public_access_cidrs is the operator's /32, passed by scripts/platform.sh; Checkov cannot see a variable without a default.
  #checkov:skip=CKV_AWS_339:Checkov's list of supported versions predates 1.37, the newest in EKS standard support (docs/measurements.md).
  name     = var.name
  version  = var.kubernetes_version
  role_arn = aws_iam_role.cluster.arn

  # The add-ons are managed below; EKS installs no unmanaged copies first.
  bootstrap_self_managed_addons = false
  enabled_cluster_log_types     = var.enabled_log_types

  access_config {
    authentication_mode = "API"
    # The administrator who applies gets an access entry with cluster admin.
    bootstrap_cluster_creator_admin_permissions = true
  }

  vpc_config {
    subnet_ids              = var.private_subnet_ids
    endpoint_private_access = true
    endpoint_public_access  = true
    public_access_cidrs     = var.api_allowed_cidrs
  }

  # Extended support costs $0.60 an hour instead of $0.10.
  upgrade_policy {
    support_type = "STANDARD"
  }

  depends_on = [aws_iam_role_policy_attachment.cluster]
}

# --- add-ons -------------------------------------------------------------------------

data "aws_eks_addon_version" "this" {
  for_each = toset(["vpc-cni", "kube-proxy", "coredns", "eks-pod-identity-agent"])

  addon_name         = each.key
  kubernetes_version = aws_eks_cluster.this.version
  most_recent        = true
}

resource "aws_eks_addon" "pod_identity_agent" {
  cluster_name  = aws_eks_cluster.this.name
  addon_name    = "eks-pod-identity-agent"
  addon_version = data.aws_eks_addon_version.this["eks-pod-identity-agent"].version
}

resource "aws_eks_addon" "kube_proxy" {
  cluster_name  = aws_eks_cluster.this.name
  addon_name    = "kube-proxy"
  addon_version = data.aws_eks_addon_version.this["kube-proxy"].version
}

resource "aws_eks_addon" "vpc_cni" {
  cluster_name  = aws_eks_cluster.this.name
  addon_name    = "vpc-cni"
  addon_version = data.aws_eks_addon_version.this["vpc-cni"].version

  configuration_values = jsonencode({
    env = merge(
      { ENABLE_PREFIX_DELEGATION = tostring(var.prefix_delegation) },
      var.prefix_delegation ? { WARM_PREFIX_TARGET = "1" } : {},
    )
  })

  pod_identity_association {
    role_arn        = aws_iam_role.vpc_cni.arn
    service_account = "aws-node"
  }

  depends_on = [aws_eks_addon.pod_identity_agent]
}

# CoreDNS needs a node, so it waits for the system node group; it tolerates
# the group's CriticalAddonsOnly taint.
resource "aws_eks_addon" "coredns" {
  cluster_name  = aws_eks_cluster.this.name
  addon_name    = "coredns"
  addon_version = data.aws_eks_addon_version.this["coredns"].version

  depends_on = [aws_eks_node_group.system]
}

# --- system node group -----------------------------------------------------------

locals {
  # Only the Project tag: the instances take their expiry from the cluster
  # (docs/adr/0002). An ExpiresAt here would change the launch template on
  # every extend and roll the node.
  node_tags = { Project = var.project_tag }

  node_config = var.system_max_pods == null ? null : <<-EOT
    MIME-Version: 1.0
    Content-Type: multipart/mixed; boundary="//"

    --//
    Content-Type: application/node.eks.aws

    ---
    apiVersion: node.eks.aws/v1alpha1
    kind: NodeConfig
    spec:
      kubelet:
        config:
          maxPods: ${var.system_max_pods}

    --//--
  EOT
}

resource "aws_launch_template" "system" {
  name_prefix            = "${var.name}-system-"
  description            = "System node group of ${var.name}: tags, IMDSv2 and the root volume"
  update_default_version = true
  user_data              = local.node_config == null ? null : base64encode(local.node_config)

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1 # pods use Pod Identity, never the node's role
  }

  block_device_mappings {
    device_name = "/dev/xvda"
    ebs {
      volume_size           = 20
      volume_type           = "gp3"
      encrypted             = true
      delete_on_termination = true
    }
  }

  dynamic "tag_specifications" {
    for_each = toset(["instance", "volume", "network-interface"])
    content {
      resource_type = tag_specifications.key
      tags          = merge(local.node_tags, { Name = "${var.name}-system" })
    }
  }
}

resource "aws_eks_node_group" "system" {
  cluster_name    = aws_eks_cluster.this.name
  node_group_name = "system"
  node_role_arn   = aws_iam_role.node["system"].arn
  subnet_ids      = var.private_subnet_ids
  ami_type        = "AL2023_ARM_64_STANDARD"
  capacity_type   = "ON_DEMAND"
  instance_types  = [var.system_instance_type]

  launch_template {
    id      = aws_launch_template.system.id
    version = aws_launch_template.system.latest_version
  }

  scaling_config {
    desired_size = 1
    min_size     = 1
    max_size     = 2
  }

  update_config {
    max_unavailable = 1
  }

  labels = { "eksp/role" = "system" }

  # Only pods that tolerate this run here: Karpenter, CoreDNS and the
  # DaemonSets. Everything else goes to Karpenter's nodes.
  taint {
    key    = "CriticalAddonsOnly"
    value  = "true"
    effect = "NO_SCHEDULE"
  }

  depends_on = [
    aws_iam_role_policy_attachment.node,
    aws_eks_addon.vpc_cni,
    aws_eks_addon.kube_proxy,
    aws_eks_addon.pod_identity_agent,
    terraform_data.egress_ready,
  ]
}

# Lets the node group wait for the private subnets' egress routes.
resource "terraform_data" "egress_ready" {
  input = var.egress_ready
}

# --- Karpenter: node access, controller identity, interruption queue ----------

resource "aws_eks_access_entry" "karpenter_node" {
  cluster_name  = aws_eks_cluster.this.name
  principal_arn = aws_iam_role.node["karpenter"].arn
  type          = "EC2_LINUX"
}

resource "aws_eks_pod_identity_association" "karpenter" {
  cluster_name    = aws_eks_cluster.this.name
  namespace       = "kube-system"
  service_account = "karpenter"
  role_arn        = aws_iam_role.karpenter.arn
}

resource "aws_sqs_queue" "interruption" {
  name                      = var.name
  message_retention_seconds = 300
  sqs_managed_sse_enabled   = true
}

data "aws_iam_policy_document" "interruption_queue" {
  statement {
    sid       = "EventBridgeSends"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.interruption.arn]
    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com", "sqs.amazonaws.com"]
    }
  }
  statement {
    sid       = "DenyHTTP"
    effect    = "Deny"
    actions   = ["sqs:*"]
    resources = [aws_sqs_queue.interruption.arn]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_sqs_queue_policy" "interruption" {
  queue_url = aws_sqs_queue.interruption.id
  policy    = data.aws_iam_policy_document.interruption_queue.json
}

locals {
  interruption_events = {
    scheduled-change = { source = ["aws.health"], detail-type = ["AWS Health Event"] }
    spot-interruption = {
      source      = ["aws.ec2"]
      detail-type = ["EC2 Spot Instance Interruption Warning"]
    }
    rebalance = {
      source      = ["aws.ec2"]
      detail-type = ["EC2 Instance Rebalance Recommendation"]
    }
    state-change = {
      source      = ["aws.ec2"]
      detail-type = ["EC2 Instance State-change Notification"]
    }
  }
}

resource "aws_cloudwatch_event_rule" "interruption" {
  for_each = local.interruption_events

  name          = "${var.name}-${each.key}"
  description   = "Karpenter interruption handling for ${var.name}"
  event_pattern = jsonencode(each.value)
}

resource "aws_cloudwatch_event_target" "interruption" {
  for_each = local.interruption_events

  rule = aws_cloudwatch_event_rule.interruption[each.key].name
  arn  = aws_sqs_queue.interruption.arn
}
