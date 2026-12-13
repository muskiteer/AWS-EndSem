variable "name_prefix" { type = string }
variable "cluster_name" { type = string }
variable "worker_service_name" { type = string }
variable "main_queue_name" { type = string }
variable "min_capacity" {
  type    = number
  default = 1
}
variable "max_capacity" {
  type    = number
  default = 10
}
variable "scale_out_threshold" {
  type    = number
  default = 5
}
variable "scale_out_evaluation_periods" {
  type    = number
  default = 1
}
variable "scale_in_evaluation_periods" {
  type    = number
  default = 5
}
variable "scale_out_cooldown" {
  type    = number
  default = 60
}
variable "scale_in_cooldown" {
  type    = number
  default = 180
}
variable "tags" { type = map(string) }
