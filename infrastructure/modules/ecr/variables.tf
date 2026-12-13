variable "name_prefix" { type = string }
variable "kms_key_arn" { type = string }
variable "force_delete" {
  type    = bool
  default = true
}
variable "max_image_count" {
  type    = number
  default = 10
}
variable "tags" { type = map(string) }
