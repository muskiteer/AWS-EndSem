locals {
  shared_worker_env = [
    { name = "INPUT_BUCKET", value = var.input_bucket_name },
    { name = "OUTPUT_BUCKET", value = var.output_bucket_name },
    { name = "TABLE_NAME", value = var.table_name },
    { name = "AWS_REGION", value = var.aws_region },
    { name = "MAX_IMAGE_BYTES", value = tostring(var.max_image_bytes) },
    { name = "MAX_PIXELS", value = tostring(var.max_pixels) },
    { name = "THUMB_MAX_SIZE", value = tostring(var.thumb_max_size) },
    { name = "LOG_LEVEL", value = var.log_level },
  ]
}

resource "aws_cloudwatch_log_group" "worker" {
  name              = "/ecs/${var.name_prefix}-worker-thumbnail"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
  tags              = merge(var.tags, { Component = "ecs-worker", Stage = "thumbnail" })
}

resource "aws_cloudwatch_log_group" "grayscale" {
  name              = "/ecs/${var.name_prefix}-worker-grayscale"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
  tags              = merge(var.tags, { Component = "ecs-worker", Stage = "grayscale" })
}

resource "aws_cloudwatch_log_group" "compress" {
  name              = "/ecs/${var.name_prefix}-worker-compress"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
  tags              = merge(var.tags, { Component = "ecs-worker", Stage = "compress" })
}

data "aws_iam_policy_document" "ecs_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "execution" {
  name               = "${var.name_prefix}-worker-exec-role"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
  tags               = merge(var.tags, { Component = "ecs-worker" })
}

resource "aws_iam_role_policy_attachment" "execution_managed" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

data "aws_iam_policy_document" "execution_kms" {
  statement {
    effect    = "Allow"
    actions   = ["kms:Decrypt"]
    resources = [var.kms_key_arn]
  }
}

resource "aws_iam_role_policy" "execution_kms" {
  name   = "${var.name_prefix}-worker-exec-kms"
  role   = aws_iam_role.execution.id
  policy = data.aws_iam_policy_document.execution_kms.json
}

# Least-privilege task role shared across worker stage containers
resource "aws_iam_role" "task" {
  name               = "${var.name_prefix}-worker-task-role"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
  tags               = merge(var.tags, { Component = "ecs-worker" })
}

data "aws_iam_policy_document" "worker_permissions" {
  statement {
    sid    = "SQSPollAndAck"
    effect = "Allow"
    actions = [
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:ChangeMessageVisibility",
      "sqs:GetQueueAttributes",
    ]
    resources = [var.main_queue_arn]
  }

  statement {
    sid     = "S3ReadInputsAndIntermediates"
    effect  = "Allow"
    actions = ["s3:GetObject"]
    resources = [
      "${var.input_bucket_arn}/users/*",
      "${var.output_bucket_arn}/users/*",
    ]
  }

  statement {
    sid       = "S3WriteOutputs"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${var.output_bucket_arn}/users/*"]
  }

  statement {
    sid    = "StepFunctionsTaskCallbacks"
    effect = "Allow"
    actions = [
      "states:SendTaskSuccess",
      "states:SendTaskFailure",
      "states:SendTaskHeartbeat",
    ]
    resources = ["*"]
  }

  statement {
    sid    = "DynamoDBClaimAndCommit"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:UpdateItem",
    ]
    resources = [var.table_arn]
  }

  statement {
    sid    = "KMSEncryptDecrypt"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:GenerateDataKey",
    ]
    resources = [var.kms_key_arn]
  }
}

resource "aws_iam_role_policy" "worker_task" {
  name   = "${var.name_prefix}-worker-task-policy"
  role   = aws_iam_role.task.id
  policy = data.aws_iam_policy_document.worker_permissions.json
}

# 1. Mandatory Thumbnail Worker (always-on SQS-polled ECS Service with queue-depth autoscaling)
resource "aws_ecs_task_definition" "worker" {
  family                   = "${var.name_prefix}-worker-thumbnail"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = tostring(var.cpu)
  memory                   = tostring(var.memory)
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name      = "worker-thumbnail"
      image     = "${var.thumbnail_repository_url}:${var.image_tag}"
      essential = true
      environment = concat(local.shared_worker_env, [
        { name = "QUEUE_URL", value = var.main_queue_url },
        { name = "WORKER_STAGE", value = "THUMBNAIL" },
        { name = "RUN_MODE", value = "POLL" },
        { name = "POLL_WAIT_SECONDS", value = tostring(var.poll_wait_seconds) },
        { name = "VISIBILITY_TIMEOUT_SECONDS", value = tostring(var.visibility_timeout_seconds) },
        { name = "LEASE_SECONDS", value = tostring(var.lease_seconds) },
      ])
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.worker.name
          awslogs-region        = var.aws_region
          awslogs-stream-prefix = "ecs"
        }
      }
    }
  ])

  tags = merge(var.tags, { Component = "ecs-worker", Stage = "thumbnail" })
}

resource "aws_ecs_service" "worker" {
  name            = "${var.name_prefix}-worker-thumbnail"
  cluster         = var.cluster_id
  task_definition = aws_ecs_task_definition.worker.arn
  desired_count   = var.desired_count
  launch_type     = "FARGATE"

  deployment_minimum_healthy_percent = 50
  deployment_maximum_percent         = 200

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = var.private_subnet_ids
    security_groups  = [var.worker_sg_id]
    assign_public_ip = false
  }

  lifecycle {
    ignore_changes = [desired_count]
  }

  tags = merge(var.tags, { Component = "ecs-worker", Stage = "thumbnail" })
}

# 2. On-demand Black & White Worker Task Definition (launched by Step Functions only if needed)
resource "aws_ecs_task_definition" "grayscale" {
  family                   = "${var.name_prefix}-worker-grayscale"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = tostring(var.ondemand_cpu)
  memory                   = tostring(var.ondemand_memory)
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name      = "worker-grayscale"
      image     = "${var.grayscale_repository_url}:${var.image_tag}"
      essential = true
      environment = concat(local.shared_worker_env, [
        { name = "WORKER_STAGE", value = "GRAYSCALE" },
        { name = "RUN_MODE", value = "ONESHOT" },
      ])
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.grayscale.name
          awslogs-region        = var.aws_region
          awslogs-stream-prefix = "ecs"
        }
      }
    }
  ])

  tags = merge(var.tags, { Component = "ecs-worker", Stage = "grayscale" })
}

# 3. On-demand Compression Worker Task Definition (launched by Step Functions only if needed)
resource "aws_ecs_task_definition" "compress" {
  family                   = "${var.name_prefix}-worker-compress"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = tostring(var.ondemand_cpu)
  memory                   = tostring(var.ondemand_memory)
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name      = "worker-compress"
      image     = "${var.compress_repository_url}:${var.image_tag}"
      essential = true
      environment = concat(local.shared_worker_env, [
        { name = "WORKER_STAGE", value = "COMPRESS" },
        { name = "RUN_MODE", value = "ONESHOT" },
      ])
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.compress.name
          awslogs-region        = var.aws_region
          awslogs-stream-prefix = "ecs"
        }
      }
    }
  ])

  tags = merge(var.tags, { Component = "ecs-worker", Stage = "compress" })
}
