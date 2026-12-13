# Autoscaling & Load Test Guide

## How Queue-Depth Scaling Works

The ECS Fargate worker scales independently of the frontend using CloudWatch `AWS/SQS ApproximateNumberOfMessagesVisible` (never CPU/memory):

| Setting | Default (`dev`/`demo`) | Behavior |
|---|---|---|
| Minimum capacity | `1` | Keeps one warm worker polling SQS (`WaitTimeSeconds=20`). |
| Maximum capacity | `5` | Caps burst spend while clearly showing scale-out. |
| Scale-out trigger | `Visible > 5` for `1 × 60s` | Step scaling adds `+1` task (`+1..+15` over threshold) or `+2` tasks (`>15` over threshold), `60s` cooldown. |
| Scale-in trigger | `Visible <= 0` for `5 × 60s` | Step scaling removes `-1` task down to `min = 1`, `180s` cooldown. |

## Load Test & Demo Evidence Procedure

1. **Baseline:** Open the CloudWatch Operations Dashboard (`<prefix>-operations`) and note `ApproximateNumberOfMessagesVisible = 0`, `DesiredTaskCount = 1`, `RunningTaskCount = 1`.
2. **Burst Upload:** Sign into the frontend and upload a burst of `20–50` valid JPEG/PNG/WebP images (in batches of 10).
3. **Capture Scale-Out:** Watch `ApproximateNumberOfMessagesVisible` climb above `5`, alarm `<prefix>-sqs-depth-scale-out` enter `ALARM`, and `DesiredTaskCount` / `RunningTaskCount` increase (`1 → 2/3/4/5`).
4. **Capture Drain & Ready State:** Watch workers drain SQS, CloudWatch logs show `imageId` completion, and frontend gallery thumbnails flip to `READY`.
5. **Capture Scale-In:** After queue depth remains `0` for ~5 minutes, `<prefix>-sqs-depth-scale-in` brings worker desired/running count back down to `1`.
6. **Capture Worker Interruption Recovery:** Stop an active worker task (`aws ecs stop-task --cluster <cluster> --task <task-id>`) while messages are in flight; observe ECS replacing the task and SQS redelivering after visibility timeout.
