# Architecture Overview

## Target AWS Topology

```mermaid
flowchart TB
    Browser["Browser (React / Vite)"] -->|HTTPS 443| ALB["Application Load Balancer (Public Subnets, 2 AZs)"]
    ALB -->|HTTP 8080| Frontend["ECS Service: frontend (ECR: frontend, Private Subnets)"]
    Browser -->|JWT + HTTPS| APIGW["API Gateway HTTP API + Cognito JWT Authorizer"]
    APIGW --> Lambda["API Lambda (Register + Options, List, Status, Presigned URLs)"]
    Lambda --> DDB[("DynamoDB Table (PK=userId, SK=imageId)")]
    Browser -->|Presigned POST| S3In[("S3 Input Bucket (Private, KMS)")]
    S3In -->|Object Created| EB["EventBridge Rule (users/ prefix)"]
    EB --> SFN["AWS Step Functions Pipeline"]
    SFN -->|"If grayscale == true (ecs:runTask.sync)"| WBW["On-Demand ECS Task: worker-grayscale (ECR: worker-grayscale)"]
    SFN -->|"If compress == true (ecs:runTask.sync)"| WCMP["On-Demand ECS Task: worker-compress (ECR: worker-compress)"]
    SFN -->|"Mandatory Stage (waitForTaskToken)"| SQS["SQS Thumbnail Queue (Long Poll 20s)"]
    SQS -->|maxReceiveCount=3| DLQ["SQS Dead Letter Queue"]
    SQS <-->|"Poll / SendTaskSuccess"| WTH["ECS Service: worker-thumbnail (ECR: worker-thumbnail, 1-10 tasks)"]
    WBW --> DDB
    WBW --> S3Out[("S3 Output Bucket (Private PNGs, KMS)")]
    WCMP --> DDB
    WCMP --> S3Out
    WTH --> DDB
    WTH --> S3Out
    CW["CloudWatch ApproximateNumberOfMessagesVisible"] -->|"Step Scaling (1-10)"| WTH
    CW -->|Alarms| SNS["SNS Alerts Topic"]
```

## Network & Compute Placement

- **VPC across 2 AZs:** Public subnets host the ALB and NAT Gateway; private subnets (`map_public_ip_on_launch = false`) host both ECS Fargate services (`ecs-frontend` and `ecs-worker`) with `assign_public_ip = false`.
- **VPC Gateway Endpoints:** Free S3 and DynamoDB Gateway Endpoints route private-subnet storage/database traffic on the AWS backbone without NAT data processing fees.
- **Security Group Isolation:**
  - `alb-sg`: Accepts `443`/`80` from `allowed_alb_cidrs`; egresses only `8080` to the VPC CIDR.
  - `frontend-sg`: Accepts `8080` **only** from `alb-sg`.
  - `worker-sg`: **Zero** inbound rules; HTTPS (`443`) egress only.
- **Separate ECS Services:** Frontend and worker share the ECS cluster (`ContainerInsights` enabled) but have independent task definitions, IAM task/execution roles, desired counts, deployment circuit breakers, and scaling policies.

## Superseded Choices (Why This Architecture)

| Earlier Blueprint | UC15 Final Decision | Rationale |
|---|---|---|
| Processor Lambda creates thumbnail | **ECS Fargate Python/Pillow worker** | Mandatory containerized worker; avoids Lambda runtime/memory limits and supports continuous SQS polling. |
| SQS → Dispatcher Lambda → Step Functions | **EventBridge → Step Functions (`.waitForTaskToken`) → SQS → ECS Fargate worker** | Step Functions branches cleanly on user-selected stages (`GRAYSCALE`, `COMPRESS`, mandatory `THUMBNAIL`) while keeping SQS queue-depth autoscaling and ECS Fargate compute intact. |
| No queue-based worker autoscaling | **CloudWatch `ApproximateNumberOfMessagesVisible` → Step Scaling** | Directly ties compute capacity to backlog depth, not CPU. |
| Username-only gallery | **Cognito User Pool + API Gateway JWT Authorizer** | Prevents unauthorized cross-user access; `userId` comes strictly from verified `claims.sub`. |
