data "archive_file" "api_zip" {
  type        = "zip"
  source_dir  = "${path.module}/../../../api"
  output_path = "${path.module}/.build/api-lambda.zip"
  excludes = [
    ".venv",
    ".venv/**",
    ".pytest_cache",
    ".pytest_cache/**",
    ".ruff_cache",
    ".ruff_cache/**",
    "tests",
    "tests/**",
    "requirements-dev.txt",
    "**/__pycache__",
    "**/__pycache__/**",
    "*.pyc",
  ]
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/lambda/${var.name_prefix}-api"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
  tags              = merge(var.tags, { Component = "lambda-api" })
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "api" {
  name               = "${var.name_prefix}-api-lambda-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
  tags               = merge(var.tags, { Component = "lambda-api" })
}

data "aws_iam_policy_document" "api_permissions" {
  statement {
    sid    = "CloudWatchLogs"
    effect = "Allow"
    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]
    resources = ["${aws_cloudwatch_log_group.api.arn}:*"]
  }

  statement {
    sid    = "DynamoDBMetadata"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
      "dynamodb:DeleteItem",
      "dynamodb:Query",
    ]
    resources = [var.table_arn]
  }

  statement {
    sid    = "S3InputPresignAndManage"
    effect = "Allow"
    actions = [
      "s3:PutObject",
      "s3:GetObject",
      "s3:DeleteObject",
    ]
    resources = ["${var.input_bucket_arn}/users/*"]
  }

  statement {
    sid    = "S3InputListHead"
    effect = "Allow"
    actions = [
      "s3:ListBucket",
    ]
    resources = [var.input_bucket_arn]
  }

  statement {
    sid    = "S3OutputPresignAndDelete"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:DeleteObject",
    ]
    resources = ["${var.output_bucket_arn}/users/*"]
  }

  statement {
    sid       = "SQSManualRetry"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [var.main_queue_arn]
  }

  dynamic "statement" {
    for_each = var.state_machine_arn != "" ? [var.state_machine_arn] : []
    content {
      sid       = "StepFunctionsRetry"
      effect    = "Allow"
      actions   = ["states:StartExecution"]
      resources = [statement.value]
    }
  }

  statement {
    sid    = "KMSDataKeyAccess"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:GenerateDataKey",
    ]
    resources = [var.kms_key_arn]
  }
}

resource "aws_iam_role_policy" "api" {
  name   = "${var.name_prefix}-api-lambda-policy"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api_permissions.json
}

resource "aws_lambda_function" "api" {
  function_name    = "${var.name_prefix}-api"
  role             = aws_iam_role.api.arn
  runtime          = "python3.12"
  handler          = "src.handlers.images.lambda_handler"
  filename         = data.archive_file.api_zip.output_path
  source_code_hash = data.archive_file.api_zip.output_base64sha256
  memory_size      = 256
  timeout          = 10

  environment {
    variables = {
      TABLE_NAME            = var.table_name
      INPUT_BUCKET          = var.input_bucket_name
      OUTPUT_BUCKET         = var.output_bucket_name
      QUEUE_URL             = var.main_queue_url
      STATE_MACHINE_ARN     = var.state_machine_arn
      MAX_IMAGE_BYTES       = tostring(var.max_image_bytes)
      MAX_BATCH_FILES       = tostring(var.max_batch_files)
      MAX_USER_IMAGES       = tostring(var.max_user_images)
      PRESIGNED_TTL_SECONDS = tostring(var.presigned_ttl_seconds)
      LOG_LEVEL             = var.log_level
    }
  }

  depends_on = [aws_cloudwatch_log_group.api]
  tags       = merge(var.tags, { Component = "lambda-api" })
}
