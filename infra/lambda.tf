# Anótalo — Lambda.

# Reconstruye el staging (codigo + dependencias que el runtime no trae,
# como groq y google-genai) cada vez que cambia el backend o requirements.
resource "null_resource" "staging_lambda" {
  triggers = {
    handler        = filesha256("${path.module}/../backend/handler.py")
    llm            = filesha256("${path.module}/../backend/llm.py")
    prompts        = filesha256("${path.module}/../backend/prompts.py")
    transcription  = filesha256("${path.module}/../backend/transcription.py")
    requisitos     = filesha256("${path.module}/../backend/requirements.txt")
  }

  provisioner "local-exec" {
    interpreter = ["powershell", "-NoProfile", "-Command"]
    command     = "& python '${path.module}/../scripts/build_lambda.py' '${path.module}/..'"
  }
}

data "archive_file" "lambda" {
  type        = "zip"
  source_dir  = "${path.module}/build/stage"
  output_path = "${path.module}/build/lambda.zip"

  excludes = [
    "__pycache__",
    "__pycache__/*",
    "*.pyc",
  ]

  depends_on = [null_resource.staging_lambda]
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

  environment {
    variables = {
      LOG_LEVEL        = "INFO"
      TZ_APP           = "America/Bogota"
      TABLA_NOTAS      = aws_dynamodb_table.notas.name
      TABLA_CONTADORES = aws_dynamodb_table.contadores.name
      BUCKET_AUDIO     = aws_s3_bucket.audio.bucket
      TOPE_NOTAS       = var.tope_notas_por_cuaderno_al_dia
      TOPE_PREGUNTAS   = var.tope_preguntas_por_cuaderno_al_dia
      TOPE_GLOBAL      = var.tope_global_notas_al_dia

      # LLM primario
      PROVIDER       = var.llm_provider
      MODEL_NAME     = var.llm_model_name
      MODEL_FALLBACK = var.llm_model_fallback

      # LLM de respaldo (vacio = sin respaldo)
      FALLBACK_PROVIDER   = var.fallback_provider
      FALLBACK_MODEL_NAME = var.fallback_model_name
      FALLBACK_API_KEY    = var.fallback_api_key
    }
  }

  depends_on = [
    aws_iam_role_policy_attachment.logs,
    aws_iam_role_policy.lambda,
    null_resource.staging_lambda,
  ]
}
