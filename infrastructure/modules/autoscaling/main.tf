resource "aws_appautoscaling_target" "worker" {
  max_capacity       = var.max_capacity
  min_capacity       = var.min_capacity
  resource_id        = "service/${var.cluster_name}/${var.worker_service_name}"
  scalable_dimension = "ecs:service:DesiredCount"
  service_namespace  = "ecs"
}

resource "aws_appautoscaling_policy" "scale_out" {
  name               = "${var.name_prefix}-worker-scale-out"
  policy_type        = "StepScaling"
  resource_id        = aws_appautoscaling_target.worker.resource_id
  scalable_dimension = aws_appautoscaling_target.worker.scalable_dimension
  service_namespace  = aws_appautoscaling_target.worker.service_namespace

  step_scaling_policy_configuration {
    adjustment_type         = "ChangeInCapacity"
    cooldown                = var.scale_out_cooldown
    metric_aggregation_type = "Maximum"

    step_adjustment {
      metric_interval_lower_bound = 0
      metric_interval_upper_bound = 10
      scaling_adjustment          = 1
    }

    step_adjustment {
      metric_interval_lower_bound = 10
      metric_interval_upper_bound = 30
      scaling_adjustment          = 2
    }

    step_adjustment {
      metric_interval_lower_bound = 30
      scaling_adjustment          = 4
    }
  }
}

resource "aws_appautoscaling_policy" "scale_in" {
  name               = "${var.name_prefix}-worker-scale-in"
  policy_type        = "StepScaling"
  resource_id        = aws_appautoscaling_target.worker.resource_id
  scalable_dimension = aws_appautoscaling_target.worker.scalable_dimension
  service_namespace  = aws_appautoscaling_target.worker.service_namespace

  step_scaling_policy_configuration {
    adjustment_type         = "ChangeInCapacity"
    cooldown                = var.scale_in_cooldown
    metric_aggregation_type = "Maximum"

    step_adjustment {
      metric_interval_upper_bound = 0
      scaling_adjustment          = -1
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "sqs_scale_out" {
  alarm_name          = "${var.name_prefix}-sqs-depth-scale-out"
  alarm_description   = "Scale out ECS worker when SQS ApproximateNumberOfMessagesVisible exceeds threshold"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = var.scale_out_evaluation_periods
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 60
  statistic           = "Maximum"
  threshold           = var.scale_out_threshold
  treat_missing_data  = "notBreaching"

  dimensions = {
    QueueName = var.main_queue_name
  }

  alarm_actions = [aws_appautoscaling_policy.scale_out.arn]
  tags          = merge(var.tags, { Component = "autoscaling" })
}

resource "aws_cloudwatch_metric_alarm" "sqs_scale_in" {
  alarm_name          = "${var.name_prefix}-sqs-depth-scale-in"
  alarm_description   = "Scale in ECS worker when SQS ApproximateNumberOfMessagesVisible stays at or below zero"
  comparison_operator = "LessThanOrEqualToThreshold"
  evaluation_periods  = var.scale_in_evaluation_periods
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 60
  statistic           = "Maximum"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  dimensions = {
    QueueName = var.main_queue_name
  }

  alarm_actions = [aws_appautoscaling_policy.scale_in.arn]
  tags          = merge(var.tags, { Component = "autoscaling" })
}
