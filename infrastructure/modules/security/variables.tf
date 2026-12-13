variable "name_prefix" { type = string }
variable "vpc_id" { type = string }
variable "vpc_cidr" { type = string }
variable "frontend_port" {
  type    = number
  default = 8080
}
variable "allowed_alb_cidrs" {
  type    = list(string)
  default = ["0.0.0.0/0"]
}
variable "tags" { type = map(string) }
