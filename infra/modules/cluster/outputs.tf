output "name" {
  description = "Cluster name."
  value       = aws_eks_cluster.this.name
}

output "endpoint" {
  description = "API server endpoint."
  value       = aws_eks_cluster.this.endpoint
}

output "certificate_authority" {
  description = "Cluster CA certificate, base64."
  value       = aws_eks_cluster.this.certificate_authority[0].data
}

output "karpenter_instance_profile" {
  description = "Instance profile for Karpenter's nodes, named in the EC2NodeClass."
  value       = aws_iam_instance_profile.karpenter_node.name
}

output "interruption_queue" {
  description = "Karpenter's interruption queue."
  value       = aws_sqs_queue.interruption.name
}

output "karpenter_ready" {
  description = "Everything Karpenter's controller needs before it is installed."
  value = [
    aws_eks_pod_identity_association.karpenter.association_id,
    aws_iam_role_policy.karpenter.id,
    aws_eks_access_entry.karpenter_node.id,
    aws_eks_addon.coredns.id,
  ]
}

output "cluster_security_group_id" {
  description = "Security group EKS made for the cluster; the system node group and Karpenter's nodes use it."
  value       = aws_eks_cluster.this.vpc_config[0].cluster_security_group_id
}
