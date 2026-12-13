variable "name_prefix" { type = string }
variable "aws_region" { type = string }
variable "cluster_id" { type = string }
variable "private_subnet_ids" { type = list(string) }
variable "frontend_sg_id" { type = string }
variable "target_group_arn" { type = string }
variable "repository_url" { type = string }
variable "image_tag" {
  type    = string
  default = "latest"
}
variable "container_port" {
  type    = number
  default = 8080
}
variable "cpu" {
  type    = number
  default = 256
}
variable "memory" {
  type    = number
  default = 512
}
variable "desired_count" {
  type    = number
  default = 1
}
variable "api_base_url" { type = string }
variable "cognito_user_pool_id" { type = string }
variable "cognito_client_id" { type = string }
variable "max_image_bytes" {
  type    = number
  default = 10485760
}
variable "max_batch_files" {
  type    = number
  default = 10
}
variable "kms_key_arn" { type = string }
variable "log_retention_days" {
  type    = number
  default = 14
}
variable "tags" { type = map(string) }
