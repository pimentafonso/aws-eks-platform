# -----------------------------------------------------------------------------
# VPC across two AZs: public subnets for the NAT (and the ALB from M3),
# private subnets for the nodes and the control plane's network interfaces.
# Egress through one NAT instance by default (docs/adr/0005).
#
#   10.40.0.0/24, 10.40.1.0/24    public, one per AZ
#   10.40.16.0/20, 10.40.32.0/20  private, one per AZ: room for the /28
#                                 prefixes of prefix delegation (docs/adr/0007)
# -----------------------------------------------------------------------------

data "aws_availability_zones" "available" {
  #checkov:skip=CKV_AWS_394:Only the first var.azs zones are used (slice below), so a new zone in the Region changes nothing.
  state = "available"
  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

locals {
  azs = slice(data.aws_availability_zones.available.names, 0, var.azs)
  public_cidrs = [
    for i in range(var.azs) : cidrsubnet(var.vpc_cidr, 8, i)
  ]
  private_cidrs = [
    for i in range(var.azs) : cidrsubnet(var.vpc_cidr, 4, i + 1)
  ]
  nat_instance = var.egress == "nat-instance"
  nat_gateway  = var.egress == "nat-gateway"
}

resource "aws_vpc" "this" {
  #checkov:skip=CKV2_AWS_11:No flow logs: the platform carries test traffic for a few hours, and the logs would cost more than they show.
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true # nodes reach the cluster's private endpoint by name
  tags                 = { Name = var.name }
}

# The default security group allows nothing.
resource "aws_default_security_group" "this" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = "${var.name}-default-unused" }
}

resource "aws_internet_gateway" "this" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = var.name }
}

resource "aws_subnet" "public" {
  count = var.azs

  vpc_id            = aws_vpc.this.id
  availability_zone = local.azs[count.index]
  cidr_block        = local.public_cidrs[count.index]
  # The NAT instance asks for its own public address; nothing else here gets one.
  map_public_ip_on_launch = false
  tags = {
    Name                     = "${var.name}-public-${local.azs[count.index]}"
    "kubernetes.io/role/elb" = "1"
  }
}

resource "aws_subnet" "private" {
  count = var.azs

  vpc_id            = aws_vpc.this.id
  availability_zone = local.azs[count.index]
  cidr_block        = local.private_cidrs[count.index]
  tags = {
    Name                              = "${var.name}-private-${local.azs[count.index]}"
    "kubernetes.io/role/internal-elb" = "1"
    # Karpenter's EC2NodeClass finds its subnets by this tag.
    "karpenter.sh/discovery" = var.name
  }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = "${var.name}-public" }
}

resource "aws_route" "public_internet" {
  route_table_id         = aws_route_table.public.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.this.id
}

resource "aws_route_table_association" "public" {
  count = var.azs

  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

# One route table per private subnet, so a NAT per AZ later only changes targets.
resource "aws_route_table" "private" {
  count = var.azs

  vpc_id = aws_vpc.this.id
  tags   = { Name = "${var.name}-private-${local.azs[count.index]}" }
}

resource "aws_route_table_association" "private" {
  count = var.azs

  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private[count.index].id
}

resource "aws_route" "private_egress" {
  count = var.azs

  route_table_id         = aws_route_table.private[count.index].id
  destination_cidr_block = "0.0.0.0/0"
  network_interface_id   = local.nat_instance ? aws_instance.nat[0].primary_network_interface_id : null
  nat_gateway_id         = local.nat_gateway ? aws_nat_gateway.this[0].id : null
}

# --- NAT instance (default) --------------------------------------------------

data "aws_ssm_parameter" "al2023_arm64" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

resource "aws_security_group" "nat" {
  count = local.nat_instance ? 1 : 0

  name        = "${var.name}-nat"
  description = "NAT instance: forwards IPv4 from the VPC to the internet"
  vpc_id      = aws_vpc.this.id
  tags        = { Name = "${var.name}-nat" }
}

resource "aws_vpc_security_group_ingress_rule" "nat_from_vpc" {
  count = local.nat_instance ? 1 : 0

  security_group_id = aws_security_group.nat[0].id
  description       = "Any traffic from the VPC to be translated"
  ip_protocol       = "-1"
  cidr_ipv4         = var.vpc_cidr
}

resource "aws_vpc_security_group_egress_rule" "nat_to_internet" {
  #checkov:skip=CKV_AWS_382:A NAT forwards whatever the nodes send to the internet; the nodes' own security groups limit what that is.
  count = local.nat_instance ? 1 : 0

  security_group_id = aws_security_group.nat[0].id
  description       = "Translated traffic to the internet"
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_instance" "nat" {
  #checkov:skip=CKV_AWS_88:A NAT instance needs a public IPv4 address; it is the egress point.
  #checkov:skip=CKV_AWS_126:Detailed monitoring costs extra and a session lasts a few hours.
  #checkov:skip=CKV2_AWS_41:The NAT instance calls no AWS API, so it has no instance profile.
  count = local.nat_instance ? 1 : 0

  ami                         = data.aws_ssm_parameter.al2023_arm64.value
  instance_type               = var.nat_instance_type
  subnet_id                   = aws_subnet.public[0].id
  vpc_security_group_ids      = [aws_security_group.nat[0].id]
  associate_public_ip_address = true # goes with the instance: nothing left to bill if it is deleted
  source_dest_check           = false
  ebs_optimized               = true
  user_data_replace_on_change = true
  user_data                   = templatefile("${path.module}/templates/nat-instance.sh.tftpl", { vpc_cidr = var.vpc_cidr })

  metadata_options {
    http_tokens   = "required"
    http_endpoint = "enabled"
  }

  root_block_device {
    encrypted   = true
    volume_type = "gp3"
    volume_size = 8
  }

  tags = { Name = "${var.name}-nat" }

  # A newer AMI must not replace the instance mid-session.
  lifecycle {
    ignore_changes = [ami]
  }
}

# --- NAT gateway (egress = "nat-gateway") -------------------------------------

resource "aws_eip" "nat" {
  count = local.nat_gateway ? 1 : 0

  domain = "vpc"
  tags   = { Name = "${var.name}-nat" }
}

resource "aws_nat_gateway" "this" {
  count = local.nat_gateway ? 1 : 0

  subnet_id     = aws_subnet.public[0].id
  allocation_id = aws_eip.nat[0].id
  tags          = { Name = "${var.name}-nat" }

  depends_on = [aws_internet_gateway.this]
}
