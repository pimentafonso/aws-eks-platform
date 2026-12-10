variable "region" {
  description = "Region of the platform."
  type        = string
  default     = "eu-west-1"
}

variable "project_tag" {
  description = "Value of the Project tag; the reaper and the budget act on it."
  type        = string
  default     = "aws-eks-platform"
}

variable "expires_at" {
  description = "UTC time after which the TTL reaper may delete the platform, as YYYY-MM-DDTHH:MM:SSZ. Set by scripts/platform.sh (now plus the session length); there is no default, so the platform cannot be deployed without an expiry."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$", var.expires_at)) && can(timeadd(var.expires_at, "0s"))
    error_message = "Use an RFC 3339 UTC time such as 2026-12-09T18:00:00Z."
  }

  # The reaper's hard cap is 10 hours after creation; a later expiry would be
  # a promise the reaper will not keep.
  validation {
    condition     = !can(timeadd(var.expires_at, "0s")) || (timecmp(var.expires_at, plantimestamp()) > 0 && timecmp(var.expires_at, timeadd(plantimestamp(), "10h")) <= 0)
    error_message = "expires_at must be in the future and at most 10 hours away."
  }
}

variable "cluster_name" {
  description = "EKS cluster name; must start with eksp, which the reaper relies on."
  type        = string
  default     = "eksp-platform"
}

variable "kubernetes_version" {
  description = "Newest Kubernetes version in EKS standard support, checked on 8 December 2026."
  type        = string
  default     = "1.37"
}

variable "api_allowed_cidrs" {
  description = "Ranges allowed to reach the public API endpoint. scripts/platform.sh passes the operator's address as a /32."
  type        = list(string)
}

variable "egress" {
  description = "nat-instance (default) or nat-gateway (docs/adr/0005)."
  type        = string
  default     = "nat-instance"
}

variable "prefix_delegation" {
  description = "VPC CNI prefix delegation (docs/adr/0007)."
  type        = bool
  default     = true
}

variable "node_max_pods" {
  description = "kubelet maxPods on Karpenter's nodes, set in the EC2NodeClass; null keeps the ENI formula (docs/adr/0007)."
  type        = number
  default     = 30
}

variable "system_max_pods" {
  description = "kubelet maxPods on the system node. Separate from node_max_pods so that measuring Karpenter's nodes does not roll the system node."
  type        = number
  default     = 30
}

variable "node_instance_types" {
  description = "Instance types Karpenter may launch. The Free plan allows t4g.micro and t4g.small among Graviton types (docs/adr/0004)."
  type        = list(string)
  default     = ["t4g.small"]
}

variable "enabled_log_types" {
  description = "Control plane log types; off by default (docs/adr/0013)."
  type        = list(string)
  default     = []
}

variable "karpenter_version" {
  description = "Karpenter chart and controller version: the newest release that supports Kubernetes 1.37 (1.15.3 on 8 December 2026)."
  type        = string
  default     = "1.15.3"
}
