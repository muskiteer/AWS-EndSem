output "frontend_repository_url" { value = aws_ecr_repository.this["frontend"].repository_url }
output "frontend_repository_arn" { value = aws_ecr_repository.this["frontend"].arn }

output "worker_thumbnail_repository_url" { value = aws_ecr_repository.this["worker_thumbnail"].repository_url }
output "worker_thumbnail_repository_arn" { value = aws_ecr_repository.this["worker_thumbnail"].arn }

output "worker_grayscale_repository_url" { value = aws_ecr_repository.this["worker_grayscale"].repository_url }
output "worker_grayscale_repository_arn" { value = aws_ecr_repository.this["worker_grayscale"].arn }

output "worker_compress_repository_url" { value = aws_ecr_repository.this["worker_compress"].repository_url }
output "worker_compress_repository_arn" { value = aws_ecr_repository.this["worker_compress"].arn }
