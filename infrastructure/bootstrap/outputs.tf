output "state_bucket_name" {
  value = aws_s3_bucket.tf_state.bucket
}

output "lock_table_name" {
  value = aws_dynamodb_table.tf_lock.name
}

output "github_deploy_role_arn" {
  value = aws_iam_role.github_actions_deploy.arn
}
