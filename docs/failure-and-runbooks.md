# Failure Semantics, DLQ & Rollback Runbooks

## Failure Handling Matrix

| Failure Mode | System Behavior |
|---|---|
| Duplicate S3/EventBridge delivery | Worker performs conditional DynamoDB claim (`UPLOADING`/`QUEUED` only). If already `READY`/`FAILED`, logs duplicate and acknowledges SQS without re-processing. |
| Worker killed mid-job | SQS message is not deleted; after `visibility_timeout_seconds` (`120s`) and DynamoDB lease expiry (`120s`), another worker claims and completes the job. ECS replaces the stopped task. |
| Transient AWS/S3/DynamoDB error | Worker catches/raises without calling `delete_message`. SQS retries up to `maxReceiveCount = 3`, then moves to DLQ. |
| Invalid or corrupt image (e.g., `.txt` renamed `.jpg`) | Worker validates real bytes via Pillow, sets DynamoDB `status = FAILED` and safe `errorCode` (`CORRUPT_IMAGE` / `UNSUPPORTED_IMAGE_FORMAT`), and **acknowledges** the SQS message to prevent poison-message loops. |
| S3 thumbnail written, DynamoDB update fails | Message remains unacknowledged; retry overwrites deterministic `thumb.webp` key and commits `READY` idempotently. |
| Message lands in DLQ | CloudWatch alarm `<prefix>-dlq-messages` (`> 0`) fires SNS email alert. |

## DLQ Investigation & Redrive Runbook

1. Inspect the DLQ message body (`imageId`, `userId`, `inputKey`) and search CloudWatch Logs `/ecs/<prefix>-worker` for `"imageId": "<id>"`.
2. Verify whether the root cause was transient (e.g., IAM/network issue now resolved) or permanent (bad payload).
3. Fix the issue or mark permanent failures `FAILED`.
4. Redrive valid messages from `<prefix>-image-dlq` back to `<prefix>-image-queue` via AWS Console (`Start DLQ redrive`) or `aws sqs start-message-move-task`.

## Rolling Deployment & Rollback Runbook

- **Automatic Rollback:** Both `ecs-frontend` and `ecs-worker` enable ECS Deployment Circuit Breaker (`enable = true, rollback = true`). Unhealthy tasks revert to the last healthy task definition automatically.
- **Manual Rollback:** Run GitHub Actions workflow `.github/workflows/rollback.yml` with the target `environment` and previous known-good immutable ECR tag (`sha-xxxxxxx`).
