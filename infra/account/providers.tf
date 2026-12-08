provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project   = "aws-eks-platform"
      Scope     = "account"
      ManagedBy = "terraform"
    }
  }
}
