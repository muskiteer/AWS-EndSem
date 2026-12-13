variable "name_prefix" { type = string }
variable "lambda_function_name" { type = string }
variable "lambda_invoke_arn" { type = string }
variable "cognito_client_id" { type = string }
variable "cognito_user_pool_endpoint" { type = string }
variable "kms_key_arn" { type = string }
variable "cors_allowed_origins" {
  type    = list(string)
  default = ["*"]
}
variable "throttling_burst_limit" {
  type    = number
  default = 50
}
variable "throttling_rate_limit" {
  type    = number
  default = 25
}
variable "log_retention_days" {
  type    = number
  default = 14
}
variable "tags" { type = map(string) }
