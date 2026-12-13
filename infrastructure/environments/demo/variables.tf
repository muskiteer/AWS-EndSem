variable "aws_region" {
  type    = string
  default = "us-east-1"
}
variable "project_name" {
  type    = string
  default = "uc15-image-platform"
}
variable "environment" {
  type    = string
  default = "demo"
}
variable "owner" {
  type    = string
  default = "IT317E-UC15"
}
variable "vpc_cidr" {
  type    = string
  default = "10.30.0.0/16"
}
variable "single_nat_gateway" {
  type    = bool
  default = true
}
variable "allowed_alb_cidrs" {
  type    = list(string)
  default = ["0.0.0.0/0"]
}
variable "acm_certificate_arn" {
  type    = string
  default = ""
}
variable "cors_allowed_origins" {
  type    = list(string)
  default = []
}
variable "frontend_port" {
  type    = number
  default = 8080
}
variable "frontend_cpu" {
  type    = number
  default = 256
}
variable "frontend_memory" {
  type    = number
  default = 512
}
variable "frontend_desired_count" {
  type    = number
  default = 1
}
variable "frontend_image_tag" {
  type    = string
  default = "initial"
}
variable "worker_cpu" {
  type    = number
  default = 512
}
variable "worker_memory" {
  type    = number
  default = 1024
}
variable "worker_desired_count" {
  type    = number
  default = 1
}
variable "worker_min_count" {
  type    = number
  default = 1
}
variable "worker_max_count" {
  type    = number
  default = 10
}
variable "worker_image_tag" {
  type    = string
  default = "initial"
}
variable "scale_out_threshold" {
  type    = number
  default = 5
}
variable "visibility_timeout_seconds" {
  type    = number
  default = 120
}
variable "max_image_bytes" {
  type    = number
  default = 10485760
}
variable "max_pixels" {
  type    = number
  default = 25000000
}
variable "max_batch_files" {
  type    = number
  default = 10
}
variable "max_user_images" {
  type    = number
  default = 100
}
variable "presigned_ttl_seconds" {
  type    = number
  default = 300
}
variable "log_retention_days" {
  type    = number
  default = 14
}
variable "log_level" {
  type    = string
  default = "INFO"
}
variable "dynamodb_deletion_protection" {
  type    = bool
  default = false
}
variable "alarm_email" {
  type    = string
  default = ""
}
variable "monthly_budget_usd" {
  type    = number
  default = 25
}
