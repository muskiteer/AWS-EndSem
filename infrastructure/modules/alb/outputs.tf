output "alb_arn" { value = aws_lb.frontend.arn }
output "alb_arn_suffix" { value = aws_lb.frontend.arn_suffix }
output "alb_dns_name" { value = aws_lb.frontend.dns_name }
output "frontend_url" { value = "https://${aws_lb.frontend.dns_name}" }
output "target_group_arn" { value = aws_lb_target_group.frontend.arn }
output "target_group_arn_suffix" { value = aws_lb_target_group.frontend.arn_suffix }
