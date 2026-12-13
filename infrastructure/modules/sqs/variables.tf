variable "name_prefix" { type = string }
variable "kms_key_arn" { type = string }
variable "visibility_timeout_seconds" {
  type    = number
  default = 120
}
variable "receive_wait_time_seconds" {
  type    = number
  default = 20
}
variable "max_receive_count" {
  type    = number
  default = 3
}
variable "tags" { type = map(string) }
