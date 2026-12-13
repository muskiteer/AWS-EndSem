resource "aws_cloudwatch_event_rule" "s3_object_created" {
  name        = "${var.name_prefix}-s3-object-created"
  description = "Route S3 Object Created events from input bucket users/ prefix to Step Functions pipeline"

  event_pattern = jsonencode({
    source      = ["aws.s3"]
    detail-type = ["Object Created"]
    detail = {
      bucket = {
        name = [var.input_bucket_name]
      }
      object = {
        key = [{ prefix = "users/" }]
      }
    }
  })

  tags = merge(var.tags, { Component = "eventbridge" })
}

data "aws_iam_policy_document" "eb_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "eb_to_sfn" {
  name               = "${var.name_prefix}-eb-sfn-role"
  assume_role_policy = data.aws_iam_policy_document.eb_assume.json
  tags               = merge(var.tags, { Component = "eventbridge" })
}

data "aws_iam_policy_document" "eb_start_sfn" {
  statement {
    effect    = "Allow"
    actions   = ["states:StartExecution"]
    resources = [var.state_machine_arn]
  }
}

resource "aws_iam_role_policy" "eb_start_sfn" {
  name   = "${var.name_prefix}-eb-start-sfn"
  role   = aws_iam_role.eb_to_sfn.id
  policy = data.aws_iam_policy_document.eb_start_sfn.json
}

resource "aws_cloudwatch_event_target" "step_functions" {
  rule      = aws_cloudwatch_event_rule.s3_object_created.name
  target_id = "uc15-sfn-pipeline-target"
  arn       = var.state_machine_arn
  role_arn  = aws_iam_role.eb_to_sfn.arn

  retry_policy {
    maximum_event_age_in_seconds = 3600
    maximum_retry_attempts       = 5
  }

  dead_letter_config {
    arn = var.dlq_arn
  }
}

data "aws_iam_policy_document" "eventbridge_to_dlq" {
  statement {
    sid     = "AllowEventBridgeSendToDLQ"
    effect  = "Allow"
    actions = ["sqs:SendMessage"]
    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }
    resources = [var.dlq_arn]
    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_cloudwatch_event_rule.s3_object_created.arn]
    }
  }
}

resource "aws_sqs_queue_policy" "dlq" {
  queue_url = var.dlq_url
  policy    = data.aws_iam_policy_document.eventbridge_to_dlq.json
}
