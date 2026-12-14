# Anótalo — CloudWatch.

resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/anotalo-api"
  retention_in_days = 7
}

resource "aws_cloudwatch_log_group" "apigw_access" {
  name              = "/aws/apigateway/anotalo-api/prod"
  retention_in_days = 7
}

resource "aws_cloudwatch_metric_alarm" "lambda_errores" {
  alarm_name          = "anotalo-lambda-errores"
  alarm_description   = "Errores de la Lambda de Anótalo (umbral > 0)."
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = aws_lambda_function.api.function_name }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
}

resource "aws_cloudwatch_metric_alarm" "lambda_throttles" {
  alarm_name          = "anotalo-lambda-throttles"
  alarm_description   = "Throttles de la Lambda de Anótalo (umbral > 0)."
  namespace           = "AWS/Lambda"
  metric_name         = "Throttles"
  dimensions          = { FunctionName = aws_lambda_function.api.function_name }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
}

resource "aws_cloudwatch_metric_alarm" "apigw_5xx" {
  alarm_name        = "anotalo-apigw-5xx"
  alarm_description = "Errores 5xx del HTTP API de Anótalo (umbral > 0)."
  namespace         = "AWS/ApiGateway"
  metric_name       = "5XXError"
  dimensions = {
    ApiId = aws_apigatewayv2_api.api.id
    Stage = aws_apigatewayv2_stage.prod.name
  }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
}
