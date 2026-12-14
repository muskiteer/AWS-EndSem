variable "name_prefix" { type = string }
variable "aws_region" { type = string }
variable "cluster_id" { type = string }
variable "private_subnet_ids" { type = list(string) }
variable "worker_sg_id" { type = string }
variable "thumbnail_repository_url" { type = string }
variable "grayscale_repository_url" { type = string }
variable "compress_repository_url" { type = string }
variable "image_tag" {
  type    = string
  default = "latest"
}
variable "cpu" {
  type    = number
  default = 512
}
variable "memory" {
  type    = number
  default = 1024
}
variable "ondemand_cpu" {
  type    = number
  default = 256
}
variable "ondemand_memory" {
  type    = number
  default = 512
}
variable "desired_count" {
  type    = number
  default = 1
}
variable "main_queue_url" { type = string }
variable "main_queue_arn" { type = string }
variable "input_bucket_name" { type = string }
variable "input_bucket_arn" { type = string }
variable "output_bucket_name" { type = string }
variable "output_bucket_arn" { type = string }
variable "table_name" { type = string }
variable "table_arn" { type = string }
variable "max_image_bytes" {
  type    = number
  default = 10485760
}
variable "max_pixels" {
  type    = number
  default = 25000000
}
variable "thumb_max_size" {
  type    = number
  default = 256
}
variable "poll_wait_seconds" {
  type    = number
  default = 20
}
variable "visibility_timeout_seconds" {
  type    = number
  default = 120
}
variable "lease_seconds" {
  type    = number
  default = 120
}
variable "log_level" {
  type    = string
  default = "INFO"
}
variable "kms_key_arn" { type = string }
variable "log_retention_days" {
  type    = number
  default = 14
}
variable "tags" { type = map(string) }
