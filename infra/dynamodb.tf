# Anótalo — DynamoDB.

# Notas de cada cuaderno + ítems internos job#<job_id>.
resource "aws_dynamodb_table" "notas" {
  name         = "anotalo-notas"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "usuario_id"
  range_key    = "nota_id"

  attribute {
    name = "usuario_id"
    type = "S"
  }

  attribute {
    name = "nota_id"
    type = "S"
  }

  # Clave del GSI "vence-hoy".
  attribute {
    name = "fecha_vencimiento"
    type = "S"
  }

  # TTL: expiran borradores sin confirmar e ítems job# a 24 h.
  ttl {
    attribute_name = "expira_en"
    enabled        = true
  }

  # Consulta de vencimientos por fecha y filtrado por cuaderno.
  global_secondary_index {
    name            = "por-fecha-vencimiento"
    hash_key        = "fecha_vencimiento"
    range_key       = "usuario_id"
    projection_type = "ALL"
  }

  # Solo atributos de clave se declaran; el resto del esquema es libre.
}

# Contadores diarios: usuario#, global# y preguntas#.
resource "aws_dynamodb_table" "contadores" {
  name         = "anotalo-contadores"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "contador_id"

  attribute {
    name = "contador_id"
    type = "S"
  }
}
