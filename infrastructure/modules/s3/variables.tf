variable "name_prefix" { type = string }
variable "kms_key_arn" { type = string }
variable "force_destroy" {
  type    = bool
  default = true
}
variable "cors_allowed_origins" {
  type    = list(string)
  default = ["*"]
}
variable "tags" { type = map(string) }
