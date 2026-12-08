provider "aws" {
  region = var.region

  # Every resource carries the project tag and the session's expiry. The TTL
  # reaper deletes billable ones once ExpiresAt has passed (docs/adr/0002).
  default_tags {
    tags = {
      Project   = var.project_tag
      ExpiresAt = var.expires_at
      Scope     = "platform"
      ManagedBy = "terraform"
    }
  }
}

# No helm binary needed, locally or in CI. The token comes from the AWS CLI
# with the caller's profile, fetched when the provider is first used, so it
# is never written to state. Until the cluster exists (a plan with empty
# state, as in CI) the provider is never contacted.
provider "helm" {
  kubernetes = {
    host                   = module.cluster.endpoint
    cluster_ca_certificate = base64decode(module.cluster.certificate_authority)
    exec = {
      api_version = "client.authentication.k8s.io/v1beta1"
      command     = "aws"
      args        = ["eks", "get-token", "--cluster-name", module.cluster.name, "--region", var.region, "--output", "json"]
    }
  }
}
