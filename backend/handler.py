"""Anótalo — handler de la Lambda (paso 3: lógica de negocio).

Puntos de entrada previstos:
- POST /notas        texto: extraer con Bedrock y guardar; audio: subir a S3 y
                     arrancar el trabajo de Transcribe.
- GET  /transcripcion/{job}: estado del trabajo de Transcribe.
- GET  /notas        listar pendientes del usuario (ScanIndexForward = false).
"""

import json
import logging
import os

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))


def lambda_handler(event, context):
    logger.info("evento recibido")
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({"mensaje": "esqueleto desplegado"}),
    }
