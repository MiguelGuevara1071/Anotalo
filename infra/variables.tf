# Anótalo — variables de Terraform.

variable "aws_region" {
  description = "Región asignada del proyecto en AWS Settings. Todos los recursos se crean solo aquí."
  type        = string
}

variable "tope_notas_por_cuaderno_al_dia" {
  description = "Límite de notas (texto o audio) por cuaderno al día."
  type        = number
  default     = 20
}

variable "tope_preguntas_por_cuaderno_al_dia" {
  description = "Límite de preguntas por cuaderno al día."
  type        = number
  default     = 30
}

variable "tope_global_notas_al_dia" {
  description = "Tope total de notas al día en toda la app."
  type        = number
  default     = 200
}

# ------------------------------------------------------------------
# LLM primario (Bedrock por defecto)
# ------------------------------------------------------------------

variable "llm_provider" {
  description = "Proveedor LLM primario. En produccion siempre 'bedrock'."
  type        = string
  default     = "bedrock"
}

variable "llm_model_name" {
  description = "Modelo primario. Para Bedrock, el cross-region inference ID."
  type        = string
  default     = "us.amazon.nova-micro-v1:0"
}

variable "llm_model_fallback" {
  description = "Segundo modelo Bedrock para errores transitorios (throttling). Ignorado si el proveedor no es Bedrock."
  type        = string
  default     = "us.amazon.nova-lite-v1:0"
}

# ------------------------------------------------------------------
# LLM de respaldo (opcional, para cuando Bedrock no esta habilitado)
# ------------------------------------------------------------------

variable "fallback_provider" {
  description = "Proveedor de respaldo si el primario falla. Dejar vacio para no tener respaldo."
  type        = string
  default     = ""
}

variable "fallback_model_name" {
  description = "Modelo del proveedor de respaldo."
  type        = string
  default     = ""
}

variable "fallback_api_key" {
  description = "API key del proveedor de respaldo. Sensible: definir en terraform.tfvars, nunca en codigo."
  type        = string
  default     = ""
  sensitive   = true
}

# ------------------------------------------------------------------
# CORS
# ------------------------------------------------------------------

variable "frontend_origins" {
  description = <<-EOT
    Orígenes permitidos para CORS.
    - Prod:  https://anotalo.amplify.app              (fijo, nunca cambia)
    - Dev:   https://preview-3v4n--anotalo.amplify.app (fijo por branch)
    - Local: http://localhost:4321                     (solo en tfvars local, no en CI/CD)
    API Gateway HTTP API no soporta wildcards en CORS, así que cada
    origen se lista explícitamente. Si en el futuro se necesitan PR
    previews dinámicos, resolver con un Lambda authorizer.
  EOT
  type        = list(string)
  default     = ["https://anotalo.amplify.app"]
}
