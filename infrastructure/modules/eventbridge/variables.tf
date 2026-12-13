variable "name_prefix" { type = string }
variable "input_bucket_name" { type = string }
variable "state_machine_arn" { type = string }
variable "dlq_arn" { type = string }
variable "dlq_url" { type = string }
variable "tags" { type = map(string) }
