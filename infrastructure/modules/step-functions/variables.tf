variable "name_prefix" { type = string }
variable "aws_region" { type = string }
variable "table_name" { type = string }
variable "table_arn" { type = string }
variable "main_queue_url" { type = string }
variable "main_queue_arn" { type = string }
variable "output_bucket_name" { type = string }
variable "cluster_arn" { type = string }
variable "private_subnet_ids" { type = list(string) }
variable "worker_sg_id" { type = string }
variable "grayscale_task_definition_arn" { type = string }
variable "compress_task_definition_arn" { type = string }
variable "worker_execution_role_arn" { type = string }
variable "worker_task_role_arn" { type = string }
variable "kms_key_arn" { type = string }
variable "log_retention_days" {
  type    = number
  default = 14
}
variable "tags" { type = map(string) }
