"""transcription.py - Operaciones de audio con S3, AWS Transcribe y Groq Whisper.

Flujo normal (Transcribe disponible):
  subir_y_lanzar() -> job async -> estado_job() / texto_de_uri() para polling

Flujo fallback (Transcribe bloqueado por SCP o no disponible):
  transcribir_con_groq() -> texto sincronico en el mismo request

El handler decide cual camino tomar segun la excepcion que recibe.
"""

import io
import json
import logging
import os
import urllib.request

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

TRANSCRIBE_ERRORES_FATALES = {
    "AccessDeniedException",     # SCP o permiso IAM faltante
    "UnauthorizedException",
}

# ------------------------------------------------------------------
# Clientes AWS (se inicializan una vez en el proceso Lambda)
# ------------------------------------------------------------------

_s3 = boto3.client("s3")
_transcribe = boto3.client(
    "transcribe",
    config=Config(retries={"max_attempts": 3, "mode": "adaptive"}),
)

# ------------------------------------------------------------------
# Transcribe (asincrono)
# ------------------------------------------------------------------

def subir_y_lanzar(bucket: str, cuaderno: str, job_id: str,
                   contenido: bytes, media_formato: str,
                   extension: str, content_type: str) -> None:
    """Sube el audio a S3 y lanza el job de Transcribe.

    Lanza ClientError si algo falla; el handler detecta si es fatal
    para caer al fallback de Groq Whisper.
    """
    llave = f"{cuaderno}/{job_id}.{extension}"
    _s3.put_object(
        Bucket=bucket,
        Key=llave,
        Body=contenido,
        ContentType=content_type,
    )
    try:
        _transcribe.start_transcription_job(
            TranscriptionJobName=job_id,
            Media={"MediaFileUri": f"s3://{bucket}/{llave}"},
            MediaFormat=media_formato,
            IdentifyLanguage=True,
        )
        logger.info("job transcribe iniciado %s (%d bytes)", job_id, len(contenido))
    except ClientError as exc:
        codigo = exc.response.get("Error", {}).get("Code", "")
        if codigo in TRANSCRIBE_ERRORES_FATALES:
            logger.warning(
                "transcribe no disponible (%s), el handler deberia usar fallback",
                codigo,
            )
        raise


def estado_job(job_id: str) -> dict:
    """Devuelve el dict TranscriptionJob de AWS tal cual."""
    return _transcribe.get_transcription_job(
        TranscriptionJobName=job_id
    )["TranscriptionJob"]


def texto_de_uri(uri: str) -> str:
    """Descarga el JSON de resultado de Transcribe y extrae el transcript."""
    with urllib.request.urlopen(uri, timeout=20) as crudo:
        datos = json.loads(crudo.read().decode("utf-8"))
    transcript = datos["results"]["transcripts"][0]["transcript"]
    if not transcript:
        logger.warning("transcripcion completada pero con texto vacio uri=%s", uri)
    else:
        logger.debug("transcripcion descargada len=%d", len(transcript))
    return transcript


def es_error_fatal(exc: ClientError) -> bool:
    """True si el error de Transcribe indica que el servicio no esta disponible."""
    codigo = exc.response.get("Error", {}).get("Code", "")
    return codigo in TRANSCRIBE_ERRORES_FATALES


# ------------------------------------------------------------------
# Groq Whisper (sincrono, fallback)
# ------------------------------------------------------------------

GROQ_WHISPER_MODEL = os.environ.get("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo")
GROQ_API_KEY       = os.environ.get("FALLBACK_API_KEY") or os.environ.get("API_KEY", "")

# Mapa de extension -> content-type para la API de Groq
_GROQ_MIME = {
    "webm": "audio/webm",
    "mp3":  "audio/mpeg",
    "wav":  "audio/wav",
    "ogg":  "audio/ogg",
    "m4a":  "audio/mp4",
}


def transcribir_con_groq(contenido: bytes, extension: str) -> str:
    """Transcribe el audio usando Groq Whisper de forma sincronica.

    Devuelve el texto transcrito.
    Lanza ValueError si GROQ_API_KEY no esta configurada.
    """
    if not GROQ_API_KEY:
        raise ValueError(
            "FALLBACK_API_KEY / API_KEY no configurada: "
            "no se puede usar Groq Whisper como fallback de Transcribe."
        )

    from groq import Groq

    client = Groq(api_key=GROQ_API_KEY)
    mime = _GROQ_MIME.get(extension, f"audio/{extension}")
    nombre_archivo = f"audio.{extension}"

    respuesta = client.audio.transcriptions.create(
        model=GROQ_WHISPER_MODEL,
        file=(nombre_archivo, io.BytesIO(contenido), mime),
        response_format="text",
    )

    # Groq devuelve el texto directo cuando response_format="text"
    texto = respuesta if isinstance(respuesta, str) else getattr(respuesta, "text", str(respuesta))
    texto = texto.strip()

    if not texto:
        logger.warning("groq whisper devolvio transcripcion vacia")
    else:
        logger.info("groq whisper transcribio %d caracteres", len(texto))

    return texto
