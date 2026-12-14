# Anótalo — raíz de Terraform.

terraform {
  required_version = ">= 1.9"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  # Región asignada del proyecto: todos los recursos regionales se crean solo aquí.
  region = var.aws_region

  default_tags {
    tags = {
      Proyecto = "anotalo"
      Gestor   = "terraform"
    }
  }
}

# Para nombrar el bucket de S3 (único globalmente) sin hardcodear la cuenta.
data "aws_caller_identity" "actual" {}
