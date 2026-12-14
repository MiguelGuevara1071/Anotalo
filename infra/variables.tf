# Anótalo — variables de Terraform.

variable "aws_region" {
  description = "Región asignada del proyecto en AWS Settings. Todos los recursos se crean solo aquí."
  type        = string
}

variable "tope_notas_por_cuaderno_al_dia" {
  description = "Límite de notas (texto o audio) por cuaderno al día; lo aplica la Lambda con escrituras condicionales."
  type        = number
  default     = 20
}

variable "tope_preguntas_por_cuaderno_al_dia" {
  description = "Límite de preguntas (cada una consume Bedrock) por cuaderno al día."
  type        = number
  default     = 30
}

variable "tope_global_notas_al_dia" {
  description = "Tope total de notas al día en toda la app, para que un enlace compartido no agote los créditos."
  type        = number
  default     = 200
}
