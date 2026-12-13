variable "name_prefix" { type = string }
variable "admin_create_user_only" {
  type    = bool
  default = false
}
variable "tags" { type = map(string) }
