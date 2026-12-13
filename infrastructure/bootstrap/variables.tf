variable "aws_region" {
  type        = string
  description = "AWS region for Terraform remote state and OIDC bootstrap"
  default     = "us-east-1"
}

variable "project_name" {
  type        = string
  description = "Project prefix"
  default     = "uc15-image-platform"
}

variable "owner" {
  type        = string
  description = "Owner tag value"
  default     = "IT317E-UC15"
}

variable "state_bucket_name" {
  type        = string
  description = "Globally unique S3 bucket name for Terraform state"
}

variable "force_destroy_state_bucket" {
  type        = bool
  description = "Allow destroying state bucket on teardown (demo use only)"
  default     = false
}

variable "create_github_oidc_provider" {
  type        = bool
  description = "Set false if GitHub OIDC provider already exists in this AWS account"
  default     = true
}

variable "github_repository" {
  type        = string
  description = "GitHub repository in owner/repo format allowed to assume the CI role"
}

variable "github_branch" {
  type        = string
  description = "Protected branch allowed to assume the deploy role"
  default     = "main"
}
