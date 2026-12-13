output "service_name" { value = aws_ecs_service.worker.name }
output "service_id" { value = aws_ecs_service.worker.id }
output "task_definition_family" { value = aws_ecs_task_definition.worker.family }
output "log_group_name" { value = aws_cloudwatch_log_group.worker.name }

output "execution_role_arn" { value = aws_iam_role.execution.arn }
output "task_role_arn" { value = aws_iam_role.task.arn }
output "grayscale_task_definition_arn" { value = aws_ecs_task_definition.grayscale.arn }
output "compress_task_definition_arn" { value = aws_ecs_task_definition.compress.arn }
