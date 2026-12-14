# Anótalo — IAM.

# Confianza: solo el servicio de Lambda puede asumir este rol.
data "aws_iam_policy_document" "asume_lambda" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "ejecucion_lambda" {
  name               = "anotalo-lambda-ejecucion"
  assume_role_policy = data.aws_iam_policy_document.asume_lambda.json
}

# Escritura de logs: política administrada, acotada a CloudWatch Logs.
resource "aws_iam_role_policy_attachment" "logs" {
  role       = aws_iam_role.ejecucion_lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# Permisos propios, solo sobre los recursos concretos que la Lambda toca.
data "aws_iam_policy_document" "lambda" {
  statement {
    sid = "DynamoDBNotas"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
      "dynamodb:DeleteItem",
      "dynamodb:Query",
    ]
    resources = [
      aws_dynamodb_table.notas.arn,
      "${aws_dynamodb_table.notas.arn}/*", # cubre el GSI
    ]
  }

  statement {
    sid       = "DynamoDBContadores"
    actions   = ["dynamodb:UpdateItem", "dynamodb:GetItem"]
    resources = [aws_dynamodb_table.contadores.arn]
  }

  statement {
    sid = "S3Audio"
    actions = [
      "s3:PutObject",
      "s3:GetObject",
      "s3:DeleteObject",
    ]
    resources = ["${aws_s3_bucket.audio.arn}/*"]
  }

  statement {
    sid       = "Transcribe"
    actions   = ["transcribe:StartTranscriptionJob", "transcribe:GetTranscriptionJob"]
    resources = ["arn:aws:transcribe:${var.aws_region}:${data.aws_caller_identity.actual.account_id}:transcription-job/*"]
  }

  statement {
    sid = "BedrockNova"
    actions = [
      "bedrock:InvokeModel",
      "bedrock:InvokeModelWithResponseStream",
    ]
    resources = [
      # Nova Micro (primario)
      "arn:aws:bedrock:${var.aws_region}::foundation-model/us.amazon.nova-micro-v1:0",
      "arn:aws:bedrock:${var.aws_region}:${data.aws_caller_identity.actual.account_id}:inference-profile/us.amazon.nova-micro-v1:0",
      # Nova Lite (fallback por cuota agotada)
      "arn:aws:bedrock:${var.aws_region}::foundation-model/us.amazon.nova-lite-v1:0",
      "arn:aws:bedrock:${var.aws_region}:${data.aws_caller_identity.actual.account_id}:inference-profile/us.amazon.nova-lite-v1:0",
    ]
  }
}

resource "aws_iam_role_policy" "lambda" {
  name   = "anotalo-lambda-politica"
  role   = aws_iam_role.ejecucion_lambda.id
  policy = data.aws_iam_policy_document.lambda.json
}
