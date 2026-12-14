"""transcription.py - Operaciones de audio con S3 y AWS Transcribe.

Responsabilidades:
  - Subir el audio a S3 y lanzar el job de transcripcion.
  - Consultar el estado de un job.
  - Descargar y parsear el resultado cuando el job termina.

Lo que NO hace este modulo:
  - Validar el payload HTTP (eso es del handler).
  - Tocar DynamoDB (eso es del handler).
  - Llamar al LLM (eso es de llm.py).
"""

import json
import logging
import urllib.request

import boto3
from botocore.config import Config

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Clientes (se inicializan una sola vez en el proceso Lambda)
# ------------------------------------------------------------------

_s3 = boto3.client("s3")
_transcribe = boto3.client(
    "transcribe",
    config=Config(retries={"max_attempts": 3, "mode": "adaptive"}),
)

# ------------------------------------------------------------------
# API publica
# ------------------------------------------------------------------

def subir_y_lanzar(bucket: str, cuaderno: str, job_id: str,
                   contenido: bytes, media_formato: str,
                   extension: str, content_type: str) -> None:
    """Sube el audio a S3 y lanza el job de transcripcion.

    No devuelve nada; lanza excepcion si algo falla.
    """
    llave = f"{cuaderno}/{job_id}.{extension}"
    _s3.put_object(
        Bucket=bucket,
        Key=llave,
        Body=contenido,
        ContentType=content_type,
    )
    _transcribe.start_transcription_job(
        TranscriptionJobName=job_id,
        Media={"MediaFileUri": f"s3://{bucket}/{llave}"},
        MediaFormat=media_formato,
        IdentifyLanguage=True,
    )
    logger.info("job de transcripcion iniciado %s (%d bytes)", job_id, len(contenido))


def estado_job(job_id: str) -> dict:
    """Devuelve el dict TranscriptionJob de AWS tal cual.

    El handler decide que hacer segun TranscriptionJobStatus.
    """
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
