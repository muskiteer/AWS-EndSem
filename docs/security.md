# Security Baseline

## Identity & Access Control

- **Cognito JWT Authorizer:** Enforces token signature, issuer, audience (`client_id`), and expiry at API Gateway before Lambda invocation.
- **Strict Ownership Enforcement:** Every DynamoDB key uses `PK = claims.sub`. Cross-user `GET`, `DELETE`, or `retry` returns `404 IMAGE_NOT_FOUND` with no data leakage.
- **GitHub Actions OIDC:** CI/CD assumes `${project}-github-oidc-deploy` via `token.actions.githubusercontent.com` restricted to the target repository, branch, and deployment environments (`dev`, `demo`). No static AWS keys are committed or stored.

## IAM Role Separation

- **API Lambda Role:** Scoped to `dynamodb:{GetItem,PutItem,UpdateItem,DeleteItem,Query}` on the metadata table, `s3:{PutObject,GetObject,DeleteObject}` on `input/users/*`, `s3:{GetObject,DeleteObject}` on `output/users/*`, and `sqs:SendMessage` on the main queue.
- **Frontend ECS Task Role:** Zero AWS data-plane permissions.
- **Worker ECS Task Role:** Restricted to `sqs:{ReceiveMessage,DeleteMessage,ChangeMessageVisibility,GetQueueAttributes}` on the main queue, `s3:GetObject` on `input/users/*`, `s3:PutObject` on `output/users/*`, and `dynamodb:{GetItem,UpdateItem}` on the metadata table.

## Transport, Storage & Container Security

- **TLS Everywhere:** ALB redirects HTTP `80` → HTTPS `443` (`ELBSecurityPolicy-TLS13-1-2-2021-06`); S3 bucket policies deny `aws:SecureTransport = false`.
- **KMS Encryption at Rest:** Customer-managed KMS key with rotation encrypts S3 buckets, SQS queues, DynamoDB, ECR repositories, SNS alerts, and CloudWatch Log Groups.
- **S3 Privacy:** Both input and output buckets enable all four `PublicAccessBlock` controls. Presigned POSTs restrict exact `key`, `Content-Type`, and `content-length-range`.
- **Input Byte Validation:** Worker enforces `MAX_IMAGE_BYTES`, `Image.MAX_IMAGE_PIXELS` (25 MP), magic-byte/header parsing, and Pillow `verify()`.
- **Container & IaC Scanning:** Both Dockerfiles run as non-root (`UID 10001` worker, `UID 101` unprivileged Nginx frontend). CI runs `gitleaks`, `checkov`, and `trivy`.
