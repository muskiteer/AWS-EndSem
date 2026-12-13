variable "name_prefix" { type = string }
variable "aws_region" { type = string }
variable "vpc_cidr" { type = string }
variable "single_nat_gateway" {
  type    = bool
  default = true
}
variable "log_retention_days" {
  type    = number
  default = 14
}
variable "kms_key_arn" { type = string }
variable "tags" { type = map(string) }
