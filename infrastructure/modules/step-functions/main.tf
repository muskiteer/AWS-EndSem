data "aws_caller_identity" "current" {}

resource "aws_cloudwatch_log_group" "sfn" {
  name              = "/aws/vendedlogs/states/${var.name_prefix}-pipeline"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
  tags              = merge(var.tags, { Component = "step-functions" })
}

data "aws_iam_policy_document" "sfn_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["states.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "sfn" {
  name               = "${var.name_prefix}-sfn-role"
  assume_role_policy = data.aws_iam_policy_document.sfn_assume.json
  tags               = merge(var.tags, { Component = "step-functions" })
}

data "aws_iam_policy_document" "sfn_permissions" {
  statement {
    sid    = "DynamoDBMetadata"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:UpdateItem",
    ]
    resources = [var.table_arn]
  }

  statement {
    sid       = "SQSEnqueueThumbnailStage"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [var.main_queue_arn]
  }

  statement {
    sid     = "ECSRunStageTasks"
    effect  = "Allow"
    actions = ["ecs:RunTask"]
    resources = [
      var.grayscale_task_definition_arn,
      var.compress_task_definition_arn,
    ]
  }

  statement {
    sid    = "ECSManageStageTasks"
    effect = "Allow"
    actions = [
      "ecs:StopTask",
      "ecs:DescribeTasks",
    ]
    resources = ["*"]
  }

  statement {
    sid     = "PassWorkerRoles"
    effect  = "Allow"
    actions = ["iam:PassRole"]
    resources = [
      var.worker_execution_role_arn,
      var.worker_task_role_arn,
    ]
  }

  statement {
    sid    = "EventBridgeManagedECSSyncRule"
    effect = "Allow"
    actions = [
      "events:PutTargets",
      "events:PutRule",
      "events:DescribeRule",
      "events:DeleteRule",
      "events:RemoveTargets",
      "events:TagResource",
      "events:UntagResource",
    ]
    resources = [
      "arn:aws:events:${var.aws_region}:${data.aws_caller_identity.current.account_id}:rule/StepFunctionsGetEventsFor*",
    ]
  }

  statement {
    sid    = "KMSEncryption"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:GenerateDataKey",
    ]
    resources = [var.kms_key_arn]
  }

  statement {
    sid    = "CloudWatchLogsDelivery"
    effect = "Allow"
    actions = [
      "logs:CreateLogDelivery",
      "logs:GetLogDelivery",
      "logs:UpdateLogDelivery",
      "logs:DeleteLogDelivery",
      "logs:ListLogDeliveries",
      "logs:PutResourcePolicy",
      "logs:DescribeResourcePolicies",
      "logs:DescribeLogGroups",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "sfn" {
  name   = "${var.name_prefix}-sfn-policy"
  role   = aws_iam_role.sfn.id
  policy = data.aws_iam_policy_document.sfn_permissions.json
}

resource "aws_sfn_state_machine" "pipeline" {
  name       = "${var.name_prefix}-pipeline"
  role_arn   = aws_iam_role.sfn.arn
  type       = "STANDARD"
  depends_on = [aws_iam_role_policy.sfn]

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.sfn.arn}:*"
    include_execution_data = true
    level                  = "ERROR"
  }

  definition = jsonencode({
    Comment = "UC15 scalable orchestrator: on-demand ECS RunTask for grayscale/compress + SQS-autoscaled worker service for mandatory thumbnail"
    StartAt = "ParseObjectKey"
    States = {
      ParseObjectKey = {
        Type = "Pass"
        Parameters = {
          "bucket.$"   = "$.detail.bucket.name"
          "inputKey.$" = "$.detail.object.key"
          "parts.$"    = "States.StringSplit($.detail.object.key, '/')"
        }
        Next = "ExtractIds"
      }

      ExtractIds = {
        Type = "Pass"
        Parameters = {
          "bucket.$"   = "$.bucket"
          "inputKey.$" = "$.inputKey"
          "userId.$"   = "States.ArrayGetItem($.parts, 1)"
          "imageId.$"  = "States.ArrayGetItem($.parts, 2)"
        }
        Next = "LoadMetadata"
      }

      LoadMetadata = {
        Type     = "Task"
        Resource = "arn:aws:states:::dynamodb:getItem"
        Parameters = {
          TableName = var.table_name
          Key = {
            PK = { "S.$" = "$.userId" }
            SK = { "S.$" = "$.imageId" }
          }
        }
        ResultPath = "$.ddb"
        Next       = "CheckRecordExists"
      }

      CheckRecordExists = {
        Type = "Choice"
        Choices = [
          {
            And = [
              { Variable = "$.ddb.Item", IsPresent = true },
              { Variable = "$.ddb.Item.inputKey.S", IsPresent = true },
            ]
            Next = "CheckAlreadyReady"
          }
        ]
        Default = "IgnoreUnmatched"
      }

      IgnoreUnmatched = {
        Type = "Succeed"
      }

      CheckAlreadyReady = {
        Type = "Choice"
        Choices = [
          {
            Variable     = "$.ddb.Item.status.S"
            StringEquals = "READY"
            Next         = "AlreadyCompleted"
          }
        ]
        Default = "MarkQueued"
      }

      AlreadyCompleted = {
        Type = "Succeed"
      }

      MarkQueued = {
        Type     = "Task"
        Resource = "arn:aws:states:::dynamodb:updateItem"
        Parameters = {
          TableName = var.table_name
          Key = {
            PK = { "S.$" = "$.userId" }
            SK = { "S.$" = "$.imageId" }
          }
          UpdateExpression         = "SET #s = :q, updatedAt = :t"
          ExpressionAttributeNames = { "#s" = "status" }
          ExpressionAttributeValues = {
            ":q" = { S = "QUEUED" }
            ":t" = { "S.$" = "$$.State.EnteredTime" }
          }
        }
        ResultPath = "$.queueUpdate"
        Next       = "InitWorkingState"
      }

      InitWorkingState = {
        Type = "Pass"
        Parameters = {
          "sourceBucket.$" = "$.bucket"
          "sourceKey.$"    = "$.inputKey"
        }
        ResultPath = "$.working"
        Next       = "CheckGrayscale"
      }

      CheckGrayscale = {
        Type = "Choice"
        Choices = [
          {
            And = [
              { Variable = "$.ddb.Item.options.M.grayscale.BOOL", IsPresent = true },
              { Variable = "$.ddb.Item.options.M.grayscale.BOOL", BooleanEquals = true },
            ]
            Next = "RunGrayscaleTask"
          }
        ]
        Default = "CheckCompression"
      }

      RunGrayscaleTask = {
        Type     = "Task"
        Resource = "arn:aws:states:::ecs:runTask.sync"
        Parameters = {
          LaunchType     = "FARGATE"
          Cluster        = var.cluster_arn
          TaskDefinition = var.grayscale_task_definition_arn
          NetworkConfiguration = {
            AwsvpcConfiguration = {
              Subnets        = var.private_subnet_ids
              SecurityGroups = [var.worker_sg_id]
              AssignPublicIp = "DISABLED"
            }
          }
          Overrides = {
            ContainerOverrides = [
              {
                Name = "worker-grayscale"
                Environment = [
                  { Name = "STAGE", Value = "GRAYSCALE" },
                  { Name = "USER_ID", "Value.$" = "$.userId" },
                  { Name = "IMAGE_ID", "Value.$" = "$.imageId" },
                  { Name = "SOURCE_BUCKET", "Value.$" = "$.working.sourceBucket" },
                  { Name = "SOURCE_KEY", "Value.$" = "$.working.sourceKey" },
                ]
              }
            ]
          }
        }
        Retry = [
          {
            ErrorEquals     = ["ECS.AmazonECSException", "ECS.LimitExceededException"]
            IntervalSeconds = 10
            MaxAttempts     = 12
            BackoffRate     = 1.35
            MaxDelaySeconds = 45
          }
        ]
        ResultPath     = "$.grayscaleTask"
        TimeoutSeconds = 600
        Catch = [
          {
            ErrorEquals = ["States.ALL"]
            ResultPath  = "$.errorInfo"
            Next        = "MarkFailed"
          }
        ]
        Next = "SetGrayscaleWorkingSource"
      }

      SetGrayscaleWorkingSource = {
        Type = "Pass"
        Parameters = {
          sourceBucket  = var.output_bucket_name
          "sourceKey.$" = "States.Format('users/{}/{}/stage_bw.png', $.userId, $.imageId)"
        }
        ResultPath = "$.working"
        Next       = "CheckCompression"
      }

      CheckCompression = {
        Type = "Choice"
        Choices = [
          {
            And = [
              { Variable = "$.ddb.Item.options.M.compress.BOOL", IsPresent = true },
              { Variable = "$.ddb.Item.options.M.compress.BOOL", BooleanEquals = true },
            ]
            Next = "RunCompressionTask"
          }
        ]
        Default = "RunThumbnailStage"
      }

      RunCompressionTask = {
        Type     = "Task"
        Resource = "arn:aws:states:::ecs:runTask.sync"
        Parameters = {
          LaunchType     = "FARGATE"
          Cluster        = var.cluster_arn
          TaskDefinition = var.compress_task_definition_arn
          NetworkConfiguration = {
            AwsvpcConfiguration = {
              Subnets        = var.private_subnet_ids
              SecurityGroups = [var.worker_sg_id]
              AssignPublicIp = "DISABLED"
            }
          }
          Overrides = {
            ContainerOverrides = [
              {
                Name = "worker-compress"
                Environment = [
                  { Name = "STAGE", Value = "COMPRESS" },
                  { Name = "USER_ID", "Value.$" = "$.userId" },
                  { Name = "IMAGE_ID", "Value.$" = "$.imageId" },
                  { Name = "SOURCE_BUCKET", "Value.$" = "$.working.sourceBucket" },
                  { Name = "SOURCE_KEY", "Value.$" = "$.working.sourceKey" },
                ]
              }
            ]
          }
        }
        Retry = [
          {
            ErrorEquals     = ["ECS.AmazonECSException", "ECS.LimitExceededException"]
            IntervalSeconds = 10
            MaxAttempts     = 12
            BackoffRate     = 1.35
            MaxDelaySeconds = 45
          }
        ]
        ResultPath     = "$.compressTask"
        TimeoutSeconds = 600
        Catch = [
          {
            ErrorEquals = ["States.ALL"]
            ResultPath  = "$.errorInfo"
            Next        = "MarkFailed"
          }
        ]
        Next = "RunThumbnailStage"
      }

      RunThumbnailStage = {
        Type     = "Task"
        Resource = "arn:aws:states:::sqs:sendMessage.waitForTaskToken"
        Parameters = {
          QueueUrl = var.main_queue_url
          MessageBody = {
            source           = "uc15.stepfunctions"
            stage            = "THUMBNAIL"
            "taskToken.$"    = "$$.Task.Token"
            "userId.$"       = "$.userId"
            "imageId.$"      = "$.imageId"
            "sourceBucket.$" = "$.working.sourceBucket"
            "sourceKey.$"    = "$.working.sourceKey"
          }
        }
        ResultPath     = "$.thumbResult"
        TimeoutSeconds = 600
        Catch = [
          {
            ErrorEquals = ["States.ALL"]
            ResultPath  = "$.errorInfo"
            Next        = "MarkFailed"
          }
        ]
        Next = "PipelineSucceeded"
      }

      PipelineSucceeded = {
        Type = "Succeed"
      }

      MarkFailed = {
        Type     = "Task"
        Resource = "arn:aws:states:::dynamodb:updateItem"
        Parameters = {
          TableName = var.table_name
          Key = {
            PK = { "S.$" = "$.userId" }
            SK = { "S.$" = "$.imageId" }
          }
          UpdateExpression         = "SET #s = :failed, errorCode = if_not_exists(errorCode, :err), updatedAt = :t"
          ExpressionAttributeNames = { "#s" = "status" }
          ExpressionAttributeValues = {
            ":failed" = { S = "FAILED" }
            ":err"    = { S = "PIPELINE_ERROR" }
            ":t"      = { "S.$" = "$$.State.EnteredTime" }
          }
        }
        Next = "PipelineFailed"
      }

      PipelineFailed = {
        Type  = "Fail"
        Error = "ImageProcessingFailed"
        Cause = "Image pipeline stage failed"
      }
    }
  })

  tags = merge(var.tags, { Component = "step-functions" })
}
