terraform {
  # 1.10+ for S3 native state locking (use_lockfile). CI and the laptop run 1.17.1.
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.73"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 3.3"
    }
  }
}
