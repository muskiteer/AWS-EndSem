output "service_name" { value = aws_ecs_service.frontend.name }
output "service_id" { value = aws_ecs_service.frontend.id }
output "task_definition_family" { value = aws_ecs_task_definition.frontend.family }
output "log_group_name" { value = aws_cloudwatch_log_group.frontend.name }
