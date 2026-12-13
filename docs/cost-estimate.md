# Cost Estimate & Resource Hygiene

## Cost Drivers & Architectural Choices

- **NAT Gateway vs VPC Endpoints:** Running tasks in private subnets with no public IPs requires outbound access to ECR, SQS, CloudWatch, and S3/DynamoDB.
  - **Chosen default (`dev`/`demo`):** `single_nat_gateway = true` (`~$32.40/mo` if left running 24/7, or `~$0.045/hr` during demo windows) paired with **free** S3 and DynamoDB Gateway Endpoints (`$0`). This avoids paying `~$7.20/mo` per Interface VPC Endpoint across 5+ services (`~$36–72/mo`).
- **Application Load Balancer:** `~$0.0225/hr` (`~$16.20/mo` if left running 24/7).
- **ECS Fargate:**
  - Frontend (`0.25 vCPU`, `0.5 GB`, 1 task): `~$0.0124/hr` (`~$9/mo` 24/7).
  - Worker (`0.5 vCPU`, `1.0 GB`, 1 baseline task): `~$0.0247/hr` (`~$18/mo` 24/7); burst up to 5 tasks adds `~$0.10/hr` only during load tests.
- **Serverless Pay-Per-Use (API Gateway, Lambda, S3, EventBridge, SQS, DynamoDB, Cognito):** Negligible (`<$1–2/mo`) at student demo volumes; KMS customer-managed key is `$1.00/mo`.

## Estimated Demo Cost (Short-Lived Evaluation)

If provisioned for a **4-hour demo & load test session** and then torn down via `terraform destroy`:
- ALB + 1 NAT Gateway + 2 Fargate tasks (~4 hours): **< $0.50 USD**
- KMS key + S3/ECR/CloudWatch Logs: **~$1.00–$1.50 USD**
- **Monthly Budget Guardrail:** `monitoring` module provisions an AWS Budget (`$25/mo` default, alerting at `80%`).

## Teardown & Cleanup Checklist

1. Run `.github/workflows/destroy.yml` (`confirm = DESTROY`) or `terraform destroy` in `infrastructure/environments/demo/` and `dev/`.
2. Verify zero running ECS services/tasks, zero NAT Gateways/Elastic IPs, zero ALBs, and empty S3/ECR resources.
3. Destroy `infrastructure/bootstrap/` only after environment state files are no longer needed.
