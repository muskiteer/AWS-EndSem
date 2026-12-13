output "alb_sg_id" { value = aws_security_group.alb.id }
output "frontend_sg_id" { value = aws_security_group.frontend.id }
output "worker_sg_id" { value = aws_security_group.worker.id }
