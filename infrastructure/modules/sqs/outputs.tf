output "main_queue_id" { value = aws_sqs_queue.main.id }
output "main_queue_arn" { value = aws_sqs_queue.main.arn }
output "main_queue_name" { value = aws_sqs_queue.main.name }
output "main_queue_url" { value = aws_sqs_queue.main.url }
output "dlq_id" { value = aws_sqs_queue.dlq.id }
output "dlq_arn" { value = aws_sqs_queue.dlq.arn }
output "dlq_name" { value = aws_sqs_queue.dlq.name }
output "dlq_url" { value = aws_sqs_queue.dlq.url }
