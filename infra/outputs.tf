# Anótalo — salidas de Terraform.

output "api_url" {
  description = "URL del HTTP API (stage prod): valor de VITE_API_URL del frontend."
  value       = aws_apigatewayv2_stage.prod.invoke_url
}

output "bucket_audio" {
  description = "Nombre del bucket S3 temporal de audio."
  value       = aws_s3_bucket.audio.bucket
}

output "tabla_notas" {
  description = "Nombre de la tabla DynamoDB de notas."
  value       = aws_dynamodb_table.notas.name
}

output "tabla_contadores" {
  description = "Nombre de la tabla DynamoDB de contadores."
  value       = aws_dynamodb_table.contadores.name
}
