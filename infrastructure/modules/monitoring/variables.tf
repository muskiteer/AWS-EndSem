variable "name_prefix" { type = string }
variable "environment" { type = string }
variable "aws_region" { type = string }
variable "kms_key_arn" { type = string }
variable "alarm_email" {
  type    = string
  default = ""
}
variable "main_queue_name" { type = string }
variable "dlq_name" { type = string }
variable "cluster_name" { type = string }
variable "worker_service_name" { type = string }
variable "worker_log_group_name" { type = string }
variable "alb_arn_suffix" { type = string }
variable "target_group_arn_suffix" { type = string }
variable "api_id" { type = string }
variable "oldest_age_threshold_seconds" {
  type    = number
  default = 180
}
variable "sustained_backlog_threshold" {
  type    = number
  default = 25
}
variable "monthly_budget_usd" {
  type    = number
  default = 25
}
variable "tags" { type = map(string) }
