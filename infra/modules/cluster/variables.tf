variable "name" {
  description = "Cluster name. Must start with the project prefix (eksp): the reaper finds a cluster's nodes and load balancers by it."
  type        = string

  validation {
    condition     = startswith(var.name, "eksp")
    error_message = "The cluster name must start with eksp."
  }
}

variable "kubernetes_version" {
  description = "Kubernetes version: the newest in standard support when M2 was built (docs/measurements.md)."
  type        = string
}

variable "project_tag" {
  description = "Value of the Project tag. Karpenter's nodes and the system node group's instances carry it, so the reaper can delete them."
  type        = string
}

variable "boundary_arn" {
  description = "Permissions boundary every IAM role carries (eksp-workload-boundary, from infra/account)."
  type        = string
}

variable "private_subnet_ids" {
  description = "Private subnets for the control plane's network interfaces and the nodes."
  type        = list(string)
}

variable "egress_ready" {
  description = "Anything from the network module that must exist before nodes boot (the private subnets' default routes)."
  type        = list(string)
  default     = []
}

variable "api_allowed_cidrs" {
  description = "Ranges allowed to reach the public API endpoint: the operator's address, set by scripts/platform.sh. Nodes use the private endpoint."
  type        = list(string)
}

variable "enabled_log_types" {
  description = "Control plane log types sent to CloudWatch Logs. Off by default: audit logs at $0.57/GB would be a visible share of a session (docs/adr/0013 decides observability)."
  type        = list(string)
  default     = []
}

variable "system_instance_type" {
  description = "Instance type of the system node group, which runs Karpenter's controller and CoreDNS (docs/adr/0006)."
  type        = string
  default     = "t4g.small"
}

variable "prefix_delegation" {
  description = "VPC CNI prefix delegation (docs/adr/0007)."
  type        = bool
  default     = true
}

variable "system_max_pods" {
  description = "kubelet maxPods on the system node; null leaves the default. Karpenter's nodes get theirs from the EC2NodeClass (docs/adr/0007)."
  type        = number
  default     = null
}
