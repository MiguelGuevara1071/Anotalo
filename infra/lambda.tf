# Anótalo — Lambda.

data "archive_file" "lambda" {
  type        = "zip"
  source_dir  = "${path.module}/../backend"
  output_path = "${path.module}/build/lambda.zip"

  excludes = [
    ".venv",
    ".venv/*",
    "__pycache__",
    "__pycache__/*",
    "pruebas_locales.py",
  ]
}

resource "aws_lambda_function" "api" {
  function_name = "anotalo-api"
  role          = aws_iam_role.ejecucion_lambda.arn

  runtime          = "python3.13"
  handler          = "handler.lambda_handler"
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256

  timeout     = 30
  memory_size = 256

  # El runtime administrado ya trae boto3; el zip lleva solo el código.
  # Si el paso 3 necesita APIs más nuevas, se empaqueta requirements.txt aquí.

  environment {
    variables = {
      LOG_LEVEL        = "INFO"
      TZ_APP           = "America/Bogota"
      TABLA_NOTAS      = aws_dynamodb_table.notas.name
      TABLA_CONTADORES = aws_dynamodb_table.contadores.name
      BUCKET_AUDIO     = aws_s3_bucket.audio.bucket
      MODELO_BEDROCK   = "us.amazon.nova-micro-v1:0"
      MODELO_FALLBACK  = "anthropic.claude-3-haiku-20240307-v1:0"
      TOPE_NOTAS       = var.tope_notas_por_cuaderno_al_dia
      TOPE_PREGUNTAS   = var.tope_preguntas_por_cuaderno_al_dia
      TOPE_GLOBAL      = var.tope_global_notas_al_dia
    }
  }

  depends_on = [
    aws_iam_role_policy_attachment.logs,
    aws_iam_role_policy.lambda,
  ]
}
