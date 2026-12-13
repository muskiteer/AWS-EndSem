variable "name_prefix" { type = string }
variable "vpc_id" { type = string }
variable "public_subnet_ids" { type = list(string) }
variable "alb_sg_id" { type = string }
variable "frontend_port" {
  type    = number
  default = 8080
}
variable "acm_certificate_arn" {
  type        = string
  default     = ""
  description = "Optional existing ACM certificate ARN. Leave empty to generate a self-signed demo cert."
}
variable "tags" { type = map(string) }
