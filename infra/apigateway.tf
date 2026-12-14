# Anótalo — API Gateway (HTTP API).

resource "aws_apigatewayv2_api" "api" {
  name          = "anotalo-api"
  protocol_type = "HTTP"

  # El cuaderno viaja en la cabecera x-cuaderno-id; el resto es JSON.
  cors_configuration {
    allow_origins = var.frontend_origins
    allow_methods = ["GET", "POST", "PATCH", "OPTIONS"]
    allow_headers = ["content-type", "x-cuaderno-id", "x-fecha-local"]
    max_age       = 3600
  }
}

resource "aws_apigatewayv2_integration" "lambda" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api.arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 15000 # corta conexiones colgadas antes; Lambda tiene 30s
}

# Una sola ruta catch-all: la Lambda despacha por ruta y método.
# OPTIONS no necesita ruta explícita: el cors_configuration del API
# responde el preflight directamente sin pasar por la Lambda.
resource "aws_apigatewayv2_route" "proxy" {
  api_id    = aws_apigatewayv2_api.api.id
  route_key = "ANY /{proxy+}"
  target    = "integrations/${aws_apigatewayv2_integration.lambda.id}"
}

resource "aws_lambda_permission" "apigw" {
  statement_id  = "permite-apigw"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}

resource "aws_apigatewayv2_stage" "prod" {
  api_id      = aws_apigatewayv2_api.api.id
  name        = "prod"
  auto_deploy = true

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.apigw_access.arn
    format = jsonencode({
      requestId      = "$context.requestId"
      routeKey       = "$context.routeKey"
      status         = "$context.status"
      responseLength = "$context.responseLength"
      integrationMs  = "$context.integrationLatency"
      ip             = "$context.identity.sourceIp"
      userAgent      = "$context.identity.userAgent"
      requestTime    = "$context.requestTime"
      errorMessage   = "$context.error.message"
    })
  }

  # Throttling de infraestructura: frena ráfagas antes de llegar a la Lambda.
  default_route_settings {
    throttling_burst_limit = 20
    throttling_rate_limit  = 10
  }

  depends_on = [aws_cloudwatch_log_group.apigw_access]
}

# Throttling por ruta para las que consumen LLM o Transcribe.
# Las rutas que solo leen/escriben DynamoDB quedan con el límite
# general (10 req/s, burst 20) definido en default_route_settings.

# /preguntas: LLM directo, la más cara en tokens.
resource "aws_apigatewayv2_route_settings" "preguntas_throttle" {
  api_id     = aws_apigatewayv2_api.api.id
  stage_name = aws_apigatewayv2_stage.prod.name
  route_key  = "POST /preguntas"

  throttling_burst_limit = 5
  throttling_rate_limit  = 2
}

# /notas: llama al LLM para clasificar cada nota de texto.
# 3/s es más que suficiente para uso real; nadie escribe 3 notas por segundo.
resource "aws_apigatewayv2_route_settings" "notas_throttle" {
  api_id     = aws_apigatewayv2_api.api.id
  stage_name = aws_apigatewayv2_stage.prod.name
  route_key  = "POST /notas"

  throttling_burst_limit = 8
  throttling_rate_limit  = 3
}

# /notas/audio: Transcribe + LLM, la ruta más cara.
# Grabar y enviar un audio toma varios segundos; 1/s es holgado para uso normal.
resource "aws_apigatewayv2_route_settings" "audio_throttle" {
  api_id     = aws_apigatewayv2_api.api.id
  stage_name = aws_apigatewayv2_stage.prod.name
  route_key  = "POST /notas/audio"

  throttling_burst_limit = 3
  throttling_rate_limit  = 1
}
