terraform {
  required_version = ">= 1.9.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.6"
    }
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.0"
    }
  }

  backend "s3" {}
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = local.common_tags
  }
}

data "aws_caller_identity" "current" {}

locals {
  name_prefix = "${var.project_name}-${var.environment}"
  common_tags = {
    Project     = var.project_name
    Environment = var.environment
    Owner       = var.owner
    ManagedBy   = "terraform"
  }
  effective_cors_origins = length(var.cors_allowed_origins) > 0 ? var.cors_allowed_origins : [module.alb.frontend_url]
}

data "aws_iam_policy_document" "kms" {
  statement {
    sid    = "AccountAdmin"
    effect = "Allow"
    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:root"]
    }
    actions   = ["kms:*"]
    resources = ["*"]
  }

  statement {
    sid    = "AWSServices"
    effect = "Allow"
    principals {
      type = "Service"
      identifiers = [
        "logs.${var.aws_region}.amazonaws.com",
        "events.amazonaws.com",
        "sns.amazonaws.com",
        "sqs.amazonaws.com",
        "s3.amazonaws.com",
      ]
    }
    actions = [
      "kms:Encrypt*",
      "kms:Decrypt*",
      "kms:ReEncrypt*",
      "kms:GenerateDataKey*",
      "kms:Describe*",
    ]
    resources = ["*"]
  }
}

resource "aws_kms_key" "main" {
  description             = "${local.name_prefix} shared encryption key"
  deletion_window_in_days = 7
  enable_key_rotation     = true
  policy                  = data.aws_iam_policy_document.kms.json
  tags                    = merge(local.common_tags, { Component = "kms" })
}

resource "aws_kms_alias" "main" {
  name          = "alias/${local.name_prefix}-main"
  target_key_id = aws_kms_key.main.key_id
}

module "networking" {
  source             = "../../modules/networking"
  name_prefix        = local.name_prefix
  aws_region         = var.aws_region
  vpc_cidr           = var.vpc_cidr
  single_nat_gateway = var.single_nat_gateway
  log_retention_days = var.log_retention_days
  kms_key_arn        = aws_kms_key.main.arn
  tags               = local.common_tags
}

module "security" {
  source            = "../../modules/security"
  name_prefix       = local.name_prefix
  vpc_id            = module.networking.vpc_id
  vpc_cidr          = var.vpc_cidr
  frontend_port     = var.frontend_port
  allowed_alb_cidrs = var.allowed_alb_cidrs
  tags              = local.common_tags
}

module "alb" {
  source              = "../../modules/alb"
  name_prefix         = local.name_prefix
  vpc_id              = module.networking.vpc_id
  public_subnet_ids   = module.networking.public_subnet_ids
  alb_sg_id           = module.security.alb_sg_id
  frontend_port       = var.frontend_port
  acm_certificate_arn = var.acm_certificate_arn
  tags                = local.common_tags
}

module "ecr" {
  source      = "../../modules/ecr"
  name_prefix = local.name_prefix
  kms_key_arn = aws_kms_key.main.arn
  tags        = local.common_tags
}

module "s3" {
  source               = "../../modules/s3"
  name_prefix          = local.name_prefix
  kms_key_arn          = aws_kms_key.main.arn
  cors_allowed_origins = local.effective_cors_origins
  tags                 = local.common_tags
}

module "dynamodb" {
  source              = "../../modules/dynamodb"
  name_prefix         = local.name_prefix
  kms_key_arn         = aws_kms_key.main.arn
  deletion_protection = var.dynamodb_deletion_protection
  tags                = local.common_tags
}

module "sqs" {
  source                     = "../../modules/sqs"
  name_prefix                = local.name_prefix
  kms_key_arn                = aws_kms_key.main.arn
  visibility_timeout_seconds = var.visibility_timeout_seconds
  receive_wait_time_seconds  = 20
  max_receive_count          = 3
  tags                       = local.common_tags
}

module "step_functions" {
  source                        = "../../modules/step-functions"
  name_prefix                   = local.name_prefix
  aws_region                    = var.aws_region
  table_name                    = module.dynamodb.table_name
  table_arn                     = module.dynamodb.table_arn
  main_queue_url                = module.sqs.main_queue_url
  main_queue_arn                = module.sqs.main_queue_arn
  output_bucket_name            = module.s3.output_bucket_name
  cluster_arn                   = aws_ecs_cluster.main.arn
  private_subnet_ids            = module.networking.private_subnet_ids
  worker_sg_id                  = module.security.worker_sg_id
  grayscale_task_definition_arn = module.ecs_worker.grayscale_task_definition_arn
  compress_task_definition_arn  = module.ecs_worker.compress_task_definition_arn
  worker_execution_role_arn     = module.ecs_worker.execution_role_arn
  worker_task_role_arn          = module.ecs_worker.task_role_arn
  kms_key_arn                   = aws_kms_key.main.arn
  log_retention_days            = var.log_retention_days
  tags                          = local.common_tags
}

module "eventbridge" {
  source            = "../../modules/eventbridge"
  name_prefix       = local.name_prefix
  input_bucket_name = module.s3.input_bucket_name
  state_machine_arn = module.step_functions.state_machine_arn
  dlq_arn           = module.sqs.dlq_arn
  dlq_url           = module.sqs.dlq_url
  tags              = local.common_tags
}

module "cognito" {
  source      = "../../modules/cognito"
  name_prefix = local.name_prefix
  tags        = local.common_tags
}

module "lambda_api" {
  source                = "../../modules/lambda-api"
  name_prefix           = local.name_prefix
  table_name            = module.dynamodb.table_name
  table_arn             = module.dynamodb.table_arn
  input_bucket_name     = module.s3.input_bucket_name
  input_bucket_arn      = module.s3.input_bucket_arn
  output_bucket_name    = module.s3.output_bucket_name
  output_bucket_arn     = module.s3.output_bucket_arn
  main_queue_url        = module.sqs.main_queue_url
  main_queue_arn        = module.sqs.main_queue_arn
  state_machine_arn     = module.step_functions.state_machine_arn
  kms_key_arn           = aws_kms_key.main.arn
  max_image_bytes       = var.max_image_bytes
  max_batch_files       = var.max_batch_files
  max_user_images       = var.max_user_images
  presigned_ttl_seconds = var.presigned_ttl_seconds
  log_retention_days    = var.log_retention_days
  log_level             = var.log_level
  tags                  = local.common_tags
}

module "api_gateway" {
  source                     = "../../modules/api-gateway"
  name_prefix                = local.name_prefix
  lambda_function_name       = module.lambda_api.function_name
  lambda_invoke_arn          = module.lambda_api.invoke_arn
  cognito_client_id          = module.cognito.client_id
  cognito_user_pool_endpoint = module.cognito.user_pool_endpoint
  kms_key_arn                = aws_kms_key.main.arn
  cors_allowed_origins       = local.effective_cors_origins
  log_retention_days         = var.log_retention_days
  tags                       = local.common_tags
}

resource "aws_ecs_cluster" "main" {
  name = "${local.name_prefix}-cluster"

  setting {
    name  = "containerInsights"
    value = "enabled"
  }

  tags = merge(local.common_tags, { Component = "ecs" })
}

module "ecs_frontend" {
  source               = "../../modules/ecs-frontend"
  name_prefix          = local.name_prefix
  aws_region           = var.aws_region
  cluster_id           = aws_ecs_cluster.main.id
  private_subnet_ids   = module.networking.private_subnet_ids
  frontend_sg_id       = module.security.frontend_sg_id
  target_group_arn     = module.alb.target_group_arn
  repository_url       = module.ecr.frontend_repository_url
  image_tag            = var.frontend_image_tag
  container_port       = var.frontend_port
  cpu                  = var.frontend_cpu
  memory               = var.frontend_memory
  desired_count        = var.frontend_desired_count
  api_base_url         = module.api_gateway.api_endpoint
  cognito_user_pool_id = module.cognito.user_pool_id
  cognito_client_id    = module.cognito.client_id
  max_image_bytes      = var.max_image_bytes
  max_batch_files      = var.max_batch_files
  kms_key_arn          = aws_kms_key.main.arn
  log_retention_days   = var.log_retention_days
  tags                 = local.common_tags
}

module "ecs_worker" {
  source                     = "../../modules/ecs-worker"
  name_prefix                = local.name_prefix
  aws_region                 = var.aws_region
  cluster_id                 = aws_ecs_cluster.main.id
  private_subnet_ids         = module.networking.private_subnet_ids
  worker_sg_id               = module.security.worker_sg_id
  thumbnail_repository_url   = module.ecr.worker_thumbnail_repository_url
  grayscale_repository_url   = module.ecr.worker_grayscale_repository_url
  compress_repository_url    = module.ecr.worker_compress_repository_url
  image_tag                  = var.worker_image_tag
  cpu                        = var.worker_cpu
  memory                     = var.worker_memory
  desired_count              = var.worker_desired_count
  main_queue_url             = module.sqs.main_queue_url
  main_queue_arn             = module.sqs.main_queue_arn
  input_bucket_name          = module.s3.input_bucket_name
  input_bucket_arn           = module.s3.input_bucket_arn
  output_bucket_name         = module.s3.output_bucket_name
  output_bucket_arn          = module.s3.output_bucket_arn
  table_name                 = module.dynamodb.table_name
  table_arn                  = module.dynamodb.table_arn
  max_image_bytes            = var.max_image_bytes
  max_pixels                 = var.max_pixels
  visibility_timeout_seconds = var.visibility_timeout_seconds
  log_level                  = var.log_level
  kms_key_arn                = aws_kms_key.main.arn
  log_retention_days         = var.log_retention_days
  tags                       = local.common_tags
}

module "autoscaling" {
  source              = "../../modules/autoscaling"
  name_prefix         = local.name_prefix
  cluster_name        = aws_ecs_cluster.main.name
  worker_service_name = module.ecs_worker.service_name
  main_queue_name     = module.sqs.main_queue_name
  min_capacity        = var.worker_min_count
  max_capacity        = var.worker_max_count
  scale_out_threshold = var.scale_out_threshold
  tags                = local.common_tags
}

module "monitoring" {
  source                  = "../../modules/monitoring"
  name_prefix             = local.name_prefix
  environment             = var.environment
  aws_region              = var.aws_region
  kms_key_arn             = aws_kms_key.main.arn
  alarm_email             = var.alarm_email
  main_queue_name         = module.sqs.main_queue_name
  dlq_name                = module.sqs.dlq_name
  cluster_name            = aws_ecs_cluster.main.name
  worker_service_name     = module.ecs_worker.service_name
  worker_log_group_name   = module.ecs_worker.log_group_name
  alb_arn_suffix          = module.alb.alb_arn_suffix
  target_group_arn_suffix = module.alb.target_group_arn_suffix
  api_id                  = module.api_gateway.api_id
  monthly_budget_usd      = var.monthly_budget_usd
  tags                    = local.common_tags
}
