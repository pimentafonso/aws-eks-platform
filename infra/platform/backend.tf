terraform {
  # The bucket name contains the account ID, so scripts/platform.sh passes it
  # at init time: -backend-config="bucket=<account-id>-eksp-tfstate"
  backend "s3" {
    key          = "platform/terraform.tfstate"
    region       = "eu-west-1"
    encrypt      = true
    use_lockfile = true
  }
}
