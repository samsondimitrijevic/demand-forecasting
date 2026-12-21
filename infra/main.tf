terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = "eu-north-1"
}

resource "aws_ecr_repository" "api" {
  name         = "price-forecast-api"
  force_delete = true
}

variable "db_password" {
  type      = string
  sensitive = true
}

variable "my_ip" {
  type = string
}

resource "aws_security_group" "db" {
  name = "energy-db-sg"

  ingress {
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = ["${var.my_ip}/32"]
  }
}

resource "aws_db_instance" "energy" {
  identifier             = "energy-db"
  engine                 = "postgres"
  instance_class         = "db.t4g.micro"
  allocated_storage      = 20
  db_name                = "energy"
  username               = "postgres"
  password               = var.db_password
  publicly_accessible    = true
  vpc_security_group_ids = [aws_security_group.db.id]
  skip_final_snapshot    = true
}

output "db_address" {
  value = aws_db_instance.energy.address
}