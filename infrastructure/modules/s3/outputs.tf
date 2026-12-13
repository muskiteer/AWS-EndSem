output "input_bucket_name" { value = aws_s3_bucket.this["input"].bucket }
output "input_bucket_arn" { value = aws_s3_bucket.this["input"].arn }
output "output_bucket_name" { value = aws_s3_bucket.this["output"].bucket }
output "output_bucket_arn" { value = aws_s3_bucket.this["output"].arn }
