"""llm.py - Capa de abstraccion de proveedores LLM para Anotalo.

Flujo de llamada:
  1. Intenta con PROVIDER (default: bedrock).
     - Si PROVIDER es bedrock, prueba MODEL_NAME y luego MODEL_FALLBACK
       ante errores transitorios (throttling, servicio no disponible).
     - Si el error es fatal (Bedrock no habilitado en la cuenta), salta
       directo al paso 2 sin probar el segundo modelo Bedrock.
  2. Si el proveedor primario falla y FALLBACK_PROVIDER esta configurado,
     lo intenta con FALLBACK_MODEL_NAME y FALLBACK_API_KEY.
  3. Si no hay FALLBACK_PROVIDER, relanza la excepcion original.

Variables de entorno:
  PROVIDER              proveedor primario              default: bedrock
  MODEL_NAME            modelo primario                 default: us.amazon.nova-micro-v1:0
  MODEL_FALLBACK        segundo modelo Bedrock          default: us.amazon.nova-lite-v1:0
  FALLBACK_PROVIDER     proveedor de respaldo           default: (ninguno, no cae)
  FALLBACK_MODEL_NAME   modelo del proveedor respaldo
  FALLBACK_API_KEY      API key del proveedor respaldo
  LLM_MAX_TOKENS        limite de tokens de salida      default: 2000
"""

import logging
import os

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Configuracion
# ------------------------------------------------------------------

PROVIDER       = os.environ.get("PROVIDER", "bedrock").lower()
MODEL_NAME     = os.environ.get("MODEL_NAME") or os.environ.get("MODELO_BEDROCK", "us.amazon.nova-micro-v1:0")
MODEL_FALLBACK = os.environ.get("MODEL_FALLBACK") or os.environ.get("MODELO_FALLBACK", "us.amazon.nova-lite-v1:0")

FALLBACK_PROVIDER   = os.environ.get("FALLBACK_PROVIDER", "").lower()
FALLBACK_MODEL_NAME = os.environ.get("FALLBACK_MODEL_NAME", "")
FALLBACK_API_KEY    = os.environ.get("FALLBACK_API_KEY", "")

MAX_TOKENS = int(os.environ.get("LLM_MAX_TOKENS", 2000))

# Errores de Bedrock que significan que el servicio no esta disponible
# para esta cuenta/modelo. Ante estos no tiene sentido probar el
# segundo modelo Bedrock: se salta directo al FALLBACK_PROVIDER.
_BEDROCK_FATALES = {
    "AccessDeniedException",     # modelo no habilitado en la cuenta
    "ResourceNotFoundException", # model ID inexistente
    "ValidationException",       # model ID mal formado
}

# Errores transitorios: vale la pena reintentar con el segundo modelo Bedrock.
_BEDROCK_TRANSITORIOS = {
    "ThrottlingException",
    "ServiceUnavailableException",
    "ModelNotReadyException",
}


# ------------------------------------------------------------------
# Implementaciones por proveedor
# Firma uniforme: (sistema, mensaje, model_name, api_key) -> str
# ------------------------------------------------------------------

def _converse_bedrock(sistema, mensaje, model_name, api_key=None):
    import boto3
    from botocore.config import Config
    from botocore.exceptions import ClientError

    bedrock = boto3.client(
        "bedrock-runtime",
        config=Config(retries={"max_attempts": 2, "mode": "adaptive"}),
    )

    ultimo_exc = None
    for modelo in (model_name, MODEL_FALLBACK):
        try:
            respuesta = bedrock.converse(
                modelId=modelo,
                system=[{"text": sistema}],
                messages=[{"role": "user", "content": [{"text": mensaje}]}],
                inferenceConfig={"maxTokens": MAX_TOKENS, "temperature": 0.0},
            )
            if modelo != model_name:
                logger.warning("bedrock: usando modelo fallback %s", modelo)
            return respuesta["output"]["message"]["content"][0]["text"]

        except ClientError as exc:
            codigo = exc.response.get("Error", {}).get("Code", "")
            ultimo_exc = exc

            if codigo in _BEDROCK_FATALES:
                # No reintenta con el segundo modelo Bedrock: el problema
                # es la cuenta, no el modelo especifico.
                logger.warning("bedrock: error fatal %s, no reintenta segundo modelo", codigo)
                raise

            if codigo in _BEDROCK_TRANSITORIOS and modelo == model_name:
                logger.warning(
                    "bedrock: %s en %s, reintentando con %s",
                    codigo, model_name, MODEL_FALLBACK,
                )
                continue

            raise

    logger.error("bedrock: ambos modelos fallaron")
    raise ultimo_exc


def _converse_groq(sistema, mensaje, model_name, api_key=None):
    from groq import Groq

    client = Groq(api_key=api_key or os.environ.get("API_KEY", ""))
    respuesta = client.chat.completions.create(
        model=model_name,
        messages=[
            {"role": "system", "content": sistema},
            {"role": "user",   "content": mensaje},
        ],
        max_completion_tokens=MAX_TOKENS,
        temperature=0,
    )
    contenido = respuesta.choices[0].message.content
    if not contenido:
        logger.error(
            "groq: contenido vacio model=%s finish_reason=%s",
            model_name, respuesta.choices[0].finish_reason,
        )
        raise ValueError(
            f"Groq devolvio contenido vacio (finish_reason={respuesta.choices[0].finish_reason}). "
            "Sube LLM_MAX_TOKENS."
        )
    return contenido


def _converse_gemini(sistema, mensaje, model_name, api_key=None):
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key or os.environ.get("API_KEY", ""))
    respuesta = client.models.generate_content(
        model=model_name,
        config=types.GenerateContentConfig(
            system_instruction=sistema,
            max_output_tokens=MAX_TOKENS,
            temperature=0,
        ),
        contents=mensaje,
    )
    return respuesta.text


# ------------------------------------------------------------------
# Registro
# ------------------------------------------------------------------

_PROVEEDORES = {
    "bedrock": _converse_bedrock,
    "groq":    _converse_groq,
    "gemini":  _converse_gemini,
}


# ------------------------------------------------------------------
# Punto de entrada publico
# ------------------------------------------------------------------

def converse(sistema: str, mensaje: str) -> str:
    """Llama al LLM con fallback automatico entre proveedores.

    Paso 1: PROVIDER con MODEL_NAME (Bedrock reintenta con MODEL_FALLBACK
            ante errores transitorios).
    Paso 2: Si falla y FALLBACK_PROVIDER esta definido, usa ese proveedor
            con FALLBACK_MODEL_NAME y FALLBACK_API_KEY.
    Paso 3: Si no hay FALLBACK_PROVIDER, relanza la excepcion original.
    """
    fn = _PROVEEDORES.get(PROVIDER)
    if fn is None:
        raise ValueError(
            f"Proveedor '{PROVIDER}' no soportado. Opciones: {', '.join(_PROVEEDORES)}"
        )

    logger.debug("llm.converse provider=%s model=%s", PROVIDER, MODEL_NAME)

    try:
        return fn(sistema, mensaje, model_name=MODEL_NAME)

    except Exception as exc_primaria:
        if not FALLBACK_PROVIDER:
            raise

        fn_fallback = _PROVEEDORES.get(FALLBACK_PROVIDER)
        if fn_fallback is None:
            logger.error(
                "llm: FALLBACK_PROVIDER='%s' no reconocido, relanzando error primario",
                FALLBACK_PROVIDER,
            )
            raise

        logger.warning(
            "llm: %s fallo (%s), usando fallback %s/%s",
            PROVIDER, type(exc_primaria).__name__,
            FALLBACK_PROVIDER, FALLBACK_MODEL_NAME,
        )

        return fn_fallback(
            sistema, mensaje,
            model_name=FALLBACK_MODEL_NAME,
            api_key=FALLBACK_API_KEY,
        )
