variable "name_prefix" { type = string }
variable "table_name" { type = string }
variable "table_arn" { type = string }
variable "input_bucket_name" { type = string }
variable "input_bucket_arn" { type = string }
variable "output_bucket_name" { type = string }
variable "output_bucket_arn" { type = string }
variable "main_queue_url" { type = string }
variable "main_queue_arn" { type = string }
variable "state_machine_arn" {
  type    = string
  default = ""
}
variable "kms_key_arn" { type = string }
variable "max_image_bytes" {
  type    = number
  default = 10485760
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
variable "tags" { type = map(string) }
