# UC15 Event-Driven, Scalable Image Processing Microservice

A production-structured, event-driven image processing microservice built for **IT317E DevOps ESE • UC15** following [UC15_Source_of_Truth_Architecture_and_Implementation_Guide.pdf](../UC15_Source_of_Truth_Architecture_and_Implementation_Guide.pdf).

## Core Architecture Decisions

- **Frontend:** Static React + TypeScript + Vite SPA served via unprivileged Nginx (`port 8080`) on **ECS Fargate** behind an HTTPS **ALB** in public subnets. Runtime `/config.json` is written at container startup (`docker-entrypoint.sh`) with zero bundled secrets.
- **API Layer:** **API Gateway HTTP API** + **Cognito JWT Authorizer** + lightweight **Python 3.12 AWS Lambda** (`api/`). Handles upload registration, presigned S3 POST generation, DynamoDB partition-key queries, fresh presigned GET URLs for `READY` thumbnails, delete, and controlled retry. Image bytes never pass through Lambda.
- **Event Flow:** Direct browser-to-S3 private upload (`s3-input`) → **EventBridge** `Object Created` rule (`users/` prefix) → **SQS Main Queue** (20s long polling) + **SQS Dead Letter Queue** (`maxReceiveCount = 3`).
- **Image Processing Worker:** Separate **Dockerized Python/Pillow ECS Fargate worker service** (`worker/`) running in private subnets with zero inbound rules and no ALB. Executes the 9-stage pipeline: long poll, validate event, verify DynamoDB record, conditional atomic claim (`UPLOADING`/`QUEUED` or expired lease → `PROCESSING`), bounded download, real byte/dimension validation, WebP thumbnail generation (`256×256` preserving aspect ratio), deterministic S3 output (`users/{userId}/{imageId}/thumb.webp`), conditional DynamoDB `READY`/`FAILED` commit, and SQS message deletion only after durable success.
- **Autoscaling:** **ECS Service Auto Scaling** on the worker service driven by **CloudWatch `AWS/SQS ApproximateNumberOfMessagesVisible`** (`min = 1`, `max = 5`, scale-out when visible messages > `5`).
- **IaC & CI/CD:** Modular **Terraform** (`infrastructure/`) with remote encrypted S3 state, KMS encryption, and **GitHub Actions + OIDC** (`.github/workflows/`) with Ruff, Pytest, Vitest, Gitleaks, Checkov, Trivy, immutable commit-SHA ECR pushes, rolling ECS deployment with circuit breaker, rollback, and destroy workflows.

## Repository Layout

```text
uc15-image-platform/
├── frontend/                  # React/Vite SPA, Nginx config, non-root Dockerfile, Vitest tests
├── worker/                    # Python/Pillow 9-stage SQS polling ECS Fargate worker + tests
├── api/                       # Python Lambda proxy handlers + moto unit tests
├── infrastructure/
│   ├── bootstrap/             # Remote S3 state bucket, DynamoDB lock table, GitHub OIDC role
│   ├── modules/               # networking, security, alb, ecr, s3, dynamodb, sqs, eventbridge,
│   │                          # cognito, lambda-api, api-gateway, ecs-frontend, ecs-worker,
│   │                          # autoscaling, monitoring
│   ├── environments/dev/      # Dev root stack
│   └── environments/demo/     # Demo root stack
├── .github/workflows/         # ci.yml, deploy.yml, rollback.yml, destroy.yml
├── docs/                      # Architecture, API, security, scaling, failure runbooks, cost
└── README.md
```

## Quick Start (Local Tests & Containers)

```bash
# 1. API Lambda unit tests
cd api && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt && .venv/bin/pytest -v

# 2. Worker unit tests & Docker build
cd ../worker && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt && .venv/bin/pytest -v
docker build -t uc15-worker:local .

# 3. Frontend lint, unit tests, build & Docker build
cd ../frontend && npm install && npm run lint && npm test && npm run build
docker build -t uc15-frontend:local .
```

## AWS Deployment & Teardown Summary

1. Configure local AWS credentials (`aws sso login` or IAM profile — never commit keys).
2. Bootstrap remote state & OIDC once in `infrastructure/bootstrap/`:
   ```bash
   cp terraform.tfvars.example terraform.tfvars
   terraform init && terraform apply
   ```
3. Configure GitHub repository variables (`AWS_REGION`, `TF_STATE_BUCKET`, `TF_LOCK_TABLE`, `PROJECT_OWNER`, `ALARM_EMAIL`) and secret (`AWS_DEPLOY_ROLE_ARN`), and enable approval gates on GitHub Environments `dev` and `demo`.
4. Trigger `.github/workflows/deploy.yml` (or run `terraform apply` inside `infrastructure/environments/demo/`).
5. **Cleanup after demo:** Run `.github/workflows/destroy.yml` with `confirm=DESTROY` (or `terraform destroy`) and verify zero lingering NAT Gateways, ALBs, or ECS tasks.

## Documentation Index

- [Architecture & Superseded Choices](docs/architecture.md)
- [API Contract & DynamoDB Data Model](docs/api.md)
- [Security Baseline & Least-Privilege IAM](docs/security.md)
- [Autoscaling & Load Test Guide](docs/scaling-and-load-test.md)
- [Failure Semantics, DLQ & Rollback Runbooks](docs/failure-and-runbooks.md)
- [Cost Estimate & Hygiene Checklist](docs/cost-estimate.md)
