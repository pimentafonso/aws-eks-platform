output "vpc_id" {
  description = "VPC ID."
  value       = aws_vpc.this.id
}

output "vpc_cidr" {
  description = "VPC range."
  value       = aws_vpc.this.cidr_block
}

output "public_subnet_ids" {
  description = "Public subnets, one per AZ."
  value       = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  description = "Private subnets for the nodes, one per AZ."
  value       = aws_subnet.private[*].id
}

output "egress_ready" {
  description = "Depends on the private subnets' default routes, so nodes are launched only once they can reach the internet."
  value       = [for r in aws_route.private_egress : r.id]
}
