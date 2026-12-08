variable "name" {
  description = "Name prefix of every resource, and the cluster name the subnets are tagged for."
  type        = string
}

variable "vpc_cidr" {
  description = "VPC range. Two /24 public subnets and two /20 private subnets are carved from it."
  type        = string
  default     = "10.40.0.0/16"
}

variable "azs" {
  description = "Number of Availability Zones, one public and one private subnet in each."
  type        = number
  default     = 2
}

variable "egress" {
  description = "IPv4 egress for the private subnets: one NAT instance (t4g.micro) or one managed NAT gateway (docs/adr/0005)."
  type        = string
  default     = "nat-instance"

  validation {
    condition     = contains(["nat-instance", "nat-gateway"], var.egress)
    error_message = "egress must be nat-instance or nat-gateway."
  }
}

variable "nat_instance_type" {
  description = "NAT instance type. t4g.nano would do, but the Free plan refuses it."
  type        = string
  default     = "t4g.micro"
}
