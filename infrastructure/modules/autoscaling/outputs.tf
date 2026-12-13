output "scale_out_alarm_name" { value = aws_cloudwatch_metric_alarm.sqs_scale_out.alarm_name }
output "scale_in_alarm_name" { value = aws_cloudwatch_metric_alarm.sqs_scale_in.alarm_name }
