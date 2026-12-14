# Architecture Overview

## Complete AWS, Processing & CI/CD Topology

```mermaid
flowchart TB
    subgraph ClientAuth["Client & Auth"]
        Browser["Browser (React / Vite) & stress.sh"]
        Cognito["Amazon Cognito User Pool (Email + JWT)"]
        Browser <-->|"Sign In / ID Token"| Cognito
    end

    subgraph NetworkEdge["VPC Public Subnets (2 AZs)"]
        ALB["HTTPS ALB (TLS 443)"]
        NAT["Single NAT Gateway"]
    end

    subgraph AppTier["Frontend & Serverless API"]
        FE["ECS Fargate: frontend (0.25 vCPU / 512 MB, Nginx + /config.json)"]
        APIGW["API Gateway HTTP API (Cognito JWT Authorizer)"]
        Lambda["API Lambda (Python 3.12, 100/user Quota, Presigned URLs)"]
        DDB[("Amazon DynamoDB: images (PK=userId, SK=imageId, KMS)")]
    end

    subgraph StorageEvents["Storage & Trigger"]
        S3In[("S3 Input Bucket (Private, KMS)")]
        S3Out[("S3 Output Bucket (Private PNG Stages + Final, KMS)")]
        EB["EventBridge Rule (users/ prefix ObjectCreated)"]
    end

    subgraph Orchestration["Step Functions & Split Workers (Private Subnets)"]
        SFN["AWS Step Functions Pipeline"]
        WBW["On-Demand ECS: worker-grayscale (0.25 vCPU / 512 MB, 12 Retries)"]
        WCMP["On-Demand ECS: worker-compress (0.25 vCPU / 512 MB, 12 Retries)"]
        SQS["SQS Thumbnail Queue (waitForTaskToken, 20s Poll)"]
        DLQ["SQS Dead Letter Queue (maxReceiveCount = 3)"]
        WTH["ECS Service: worker-thumbnail (0.5 vCPU / 1024 MB, 1..10 Tasks)"]
    end

    subgraph Observability["Security, Autoscaling & Monitoring"]
        KMS["AWS KMS CMK (S3, DDB, SQS, ECR, Logs, SNS)"]
        CW["CloudWatch Alarms & Operations Dashboard (VPC Flow Logs + ContainerInsights)"]
        AAS["Application Auto Scaling (Visible > 5: +1/+2/+4, Cooldown 60s)"]
        SNS["SNS Alerts & AWS Budgets ($25/mo)"]
    end

    subgraph CICD["CI/CD & Registry"]
        GH["GitHub Actions (ci, deploy, rollback, destroy via OIDC)"]
        ECR["4 Amazon ECR Repos (frontend, thumbnail, grayscale, compress, KMS)"]
        TFState[("Terraform Remote State (Bootstrap S3 + DynamoDB Lock)")]
    end

    Browser -->|"HTTPS 443"| ALB
    ALB -->|"HTTP 8080"| FE
    Browser -->|"JWT + HTTPS"| APIGW
    APIGW --> Lambda
    Lambda <--> DDB
    Lambda -->|"Presigned POST / GET"| S3In
    Lambda -->|"Presigned PNG Download"| S3Out
    Browser -->|"Direct Presigned POST"| S3In

    S3In -->|"Object Created"| EB
    EB -->|"StartExecution"| SFN
    SFN <-->|"Read Options"| DDB
    SFN -->|"If grayscale == true (ecs:runTask.sync)"| WBW
    SFN -->|"If compress == true (ecs:runTask.sync)"| WCMP
    WBW <-->|"Read Input / Write stage_bw.png"| S3Out
    WBW --> DDB
    WCMP <-->|"Read Stage / Write stage_compress.png"| S3Out
    WCMP --> DDB

    SFN -->|"Mandatory Stage (.waitForTaskToken)"| SQS
    SQS -->|maxReceiveCount=3| DLQ
    SQS <-->|"Poll / SendTaskSuccess"| WTH
    WTH -->|"Write Final PNG (max 256x256)"| S3Out
    WTH -->|"Update Status = READY"| DDB

    SQS -->|"ApproximateNumberOfMessagesVisible"| CW
    CW --> AAS
    AAS -->|"Scale DesiredCount 1..10"| WTH
    CW --> SNS

    GH -->|"Trivy Scan & Push sha-tag"| ECR
    GH -->|"OIDC Assume Role + Terraform Apply"| TFState
    ECR -.->|"Pull Images via NAT"| FE
    ECR -.->|"Pull Images via NAT"| WBW
    ECR -.->|"Pull Images via NAT"| WCMP
    ECR -.->|"Pull Images via NAT"| WTH
```

## Step Functions Multi-Stage Orchestration

```mermaid
flowchart LR
    Start(["EventBridge S3 ObjectCreated"]) --> ReadMeta["Read Image Options from DynamoDB"]
    ReadMeta --> CheckGW{"grayscale == true?"}
    CheckGW -->|"Yes"| RunGray["RunGrayscaleTask (ECS RunTask.sync, 12 Retries)"]
    RunGray --> SetGW["Update Working Source: stage_bw.png"]
    CheckGW -->|"No"| CheckComp{"compress == true?"}
    SetGW --> CheckComp
    CheckComp -->|"Yes"| RunComp["RunCompressionTask (ECS RunTask.sync, 12 Retries)"]
    RunComp --> SetComp["Update Working Source: stage_compress.png"]
    CheckComp -->|"No"| EnqueueSQS["EnqueueThumbnail (SQS waitForTaskToken)"]
    SetComp --> EnqueueSQS
    EnqueueSQS -->|"worker-thumbnail SendTaskSuccess"| MarkDone(["Status: READY in DynamoDB"])
```

## ASCII Overview (Terminal Friendly)

```text
GitHub Actions (ci, deploy, rollback, destroy via OIDC)
  |-- Builds & scans 4 images -> Amazon ECR (frontend, worker-thumbnail, worker-grayscale, worker-compress)
  +-- Terraform Apply (Bootstrap S3 + DynamoDB Lock) -> Deploys & updates AWS stack

Browser / stress.sh <---> Amazon Cognito (JWT)
  |-- HTTPS 443 ---------> Public ALB ---> Private ECS: frontend (0.25 vCPU, Nginx + React)
  |-- Bearer JWT --------> API Gateway HTTP API ---> API Lambda <---> DynamoDB (images)
  +-- Presigned POST ----> S3 Input Bucket (KMS)
                               | ObjectCreated
                               v
                         EventBridge Rule ---> AWS Step Functions (pipeline)
                           |-- [if grayscale] ECS RunTask.sync: worker-grayscale (0.25 vCPU, 12 retries) -> stage_bw.png
                           |-- [if compress]  ECS RunTask.sync: worker-compress  (0.25 vCPU, 12 retries) -> stage_compress.png
                           +-- [mandatory]    SQS Queue (.waitForTaskToken) ---> DLQ (after 3 failures)
                                                |
                                                v (CloudWatch Visible > 5 -> App Auto Scaling 1..10)
                                              ECS Service: worker-thumbnail (0.5 vCPU)
                                                |-- Final PNG (max 256x256) -> S3 Output Bucket (KMS)
                                                |-- Status = READY          -> DynamoDB
                                                +-- SendTaskSuccess         -> Step Functions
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
