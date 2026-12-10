output "cluster_name" {
  description = "EKS cluster name."
  value       = module.cluster.name
}

output "region" {
  description = "Region of the platform."
  value       = var.region
}

output "vpc_id" {
  description = "VPC ID, for the leftover check."
  value       = module.network.vpc_id
}

output "expires_at" {
  description = "When the reaper may delete the platform."
  value       = var.expires_at
}
