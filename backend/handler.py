"""Anotalo - handler de la Lambda (paso 3: logica de negocio).

Despacho por ruta y metodo (HTTP API, formato de payload 2.0, ruta catch-all
ANY /{proxy+} implementada en Terraform). Contrato: docs/arquitectura.md.

Orden unificado de cada solicitud: validar payload -> consumir contador
diario con escritura condicional -> solo entonces gastar Bedrock o
S3 + Transcribe.
"""

import base64
import json
import logging
import os
import re
import time
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.config import Config
from botocore.exceptions import ClientError

import llm
import prompts
import transcription

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

TABLA_NOTAS = os.environ["TABLA_NOTAS"]
TABLA_CONTADORES = os.environ["TABLA_CONTADORES"]
BUCKET_AUDIO = os.environ["BUCKET_AUDIO"]
TOPE_NOTAS = int(os.environ.get("TOPE_NOTAS", 20))
TOPE_PREGUNTAS = int(os.environ.get("TOPE_PREGUNTAS", 30))
TOPE_GLOBAL = int(os.environ.get("TOPE_GLOBAL", 200))
TZ_APP = os.environ.get("TZ_APP", "America/Bogota")

MAX_TEXTO = 500
MAX_PREGUNTA = 300
MAX_DURACION_AUDIO = 60
MAX_BYTES_AUDIO = 4 * 1024 * 1024
TTL_SEGUNDOS = 24 * 60 * 60

TIPOS_NOTA = {"me_deben", "debo", "recordatorio"}
# formato recibido -> (MediaFormat de Transcribe, extension, content-type)
FORMATOS_AUDIO = {
    "webm": ("webm", "webm", "audio/webm"),
    "mp3": ("mp3", "mp3", "audio/mpeg"),
    "wav": ("wav", "wav", "audio/wav"),
    "ogg": ("ogg", "ogg", "audio/ogg"),
    "m4a": ("mp4", "m4a", "audio/mp4"),
}

_dynamodb = boto3.resource("dynamodb")
_notas = _dynamodb.Table(TABLA_NOTAS)
_contadores = _dynamodb.Table(TABLA_CONTADORES)


class ErrorApi(Exception):
    def __init__(self, status, codigo, mensaje):
        super().__init__(mensaje)
        self.status = status
        self.codigo = codigo
        self.mensaje = mensaje


def _respuesta(status, cuerpo):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, POST, PATCH, OPTIONS",
            "Access-Control-Allow-Headers": "content-type, x-cuaderno-id, x-fecha-local",
        },
        "body": json.dumps(cuerpo, ensure_ascii=False),
    }


def _error(status, codigo, mensaje):
    return _respuesta(
        status, {"error": {"codigo": codigo, "mensaje": mensaje}}
    )


def _cuaderno(event):
    cabeceras = event.get("headers") or {}
    valor = cabeceras.get("x-cuaderno-id")
    if not valor:
        raise ErrorApi(400, "CUADERNO_INVALIDO", "Falta la cabecera x-cuaderno-id.")
    try:
        if str(uuid.UUID(valor)) != valor.lower():
            raise ValueError(valor)
    except (ValueError, AttributeError, TypeError):
        raise ErrorApi(400, "CUADERNO_INVALIDO", "La cabecera x-cuaderno-id no es un UUID valido.")
    return valor


def _cuerpo(event):
    try:
        dato = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return {}
    return dato if isinstance(dato, dict) else {}


def _zona():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(TZ_APP)
    except Exception:  # sin tzdata en el runtime: Colombia es UTC-5 fijo
        return timezone(timedelta(hours=-5))


def _ahora_local():
    return datetime.now(_zona())


def _fecha_local(cabeceras=None):
    # El frontend envia x-fecha-local: YYYY-MM-DD (fecha del navegador).
    # Si llega y es valida la usamos directamente: funciona para cualquier
    # pais sin importar la zona horaria del servidor.
    # Si no llega (peticion directa a la API), calculamos con TZ_APP.
    if cabeceras:
        valor = cabeceras.get("x-fecha-local", "")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", valor):
            return valor
    return datetime.now(_zona()).date().isoformat()


def _log_advertencia(cuaderno, motivo):
    logger.warning("solicitud bloqueada: %s (cuaderno %s...)", motivo, cuaderno[:8])


class _Limite(ErrorApi):
    pass


def _consumir_contador(cuaderno, contador_id, tope, codigo, mensaje):
    try:
        _contadores.update_item(
            Key={"contador_id": contador_id},
            UpdateExpression="ADD valor :uno",
            ConditionExpression=Attr("valor").not_exists() | Attr("valor").lt(tope),
            ExpressionAttributeValues={":uno": 1},
        )
    except ClientError as exc:
        if "ConditionalCheckFailedException" in str(exc):
            _log_advertencia(cuaderno, f"{codigo} ({contador_id})")
            raise _Limite(429, codigo, mensaje)
        raise
    logger.info("contador consumido %s", contador_id.split("#")[0])


def _consumir_contadores_de_nota(cuaderno, cabeceras):
    fecha = _fecha_local(cabeceras)
    _consumir_contador(
        cuaderno,
        f"usuario#{cuaderno}#{fecha}",
        TOPE_NOTAS,
        "LIMITE_DIARIO",
        "Ya registraste tus notas de hoy.",
    )
    _consumir_contador(
        cuaderno,
        f"global#{fecha}",
        TOPE_GLOBAL,
        "CUPO_GLOBAL",
        "La app alcanzo su cupo de hoy; prueba manana.",
    )



def _json_de_texto(texto):
    limpio = texto.strip()
    if limpio.startswith("```"):
        limpio = re.sub(r"^```[a-zA-Z]*\n?|```$", "", limpio).strip()
    inicio, fin = limpio.find("{"), limpio.rfind("}")
    if inicio == -1 or fin == -1:
        raise ValueError("sin objeto JSON")
    return json.loads(limpio[inicio : fin + 1])


def _extraer_con_bedrock(cuaderno, texto):
    hoy = _fecha_local()
    sistema, mensaje = prompts.extraer_nota(texto, hoy)
    for intento in (1, 2):
        try:
            respuesta_llm = llm.converse(sistema, mensaje)
            datos = _json_de_texto(respuesta_llm)
        except (ValueError, json.JSONDecodeError) as exc:
            logger.error(
                "extraccion fallo intento=%d (%s) cuaderno=%s respuesta=%r",
                intento, type(exc).__name__, cuaderno[:8], locals().get("respuesta_llm", ""),
            )
            if intento == 2:
                raise ErrorApi(502, "PROVEEDOR_INDISPONIBLE", "No pudimos interpretar la nota; intenta de nuevo.")
            continue
        except ClientError as exc:
            logger.error("error de AWS en extraccion intento=%d cuaderno=%s: %s", intento, cuaderno[:8], exc)
            if intento == 2:
                raise ErrorApi(502, "PROVEEDOR_INDISPONIBLE", "No pudimos interpretar la nota; intenta de nuevo.")
            continue
        tipo = datos.get("tipo")
        if tipo not in TIPOS_NOTA or not datos.get("detalle"):
            logger.error(
                "extraccion devolvio estructura invalida intento=%d tipo=%r detalle=%r cuaderno=%s",
                intento, tipo, datos.get("detalle"), cuaderno[:8],
            )
            if intento == 2:
                raise ErrorApi(502, "PROVEEDOR_INDISPONIBLE", "No pudimos interpretar la nota; intenta de nuevo.")
            continue
        nota = {
            "tipo": tipo,
            "detalle": str(datos["detalle"])[:MAX_TEXTO],
            "persona": datos.get("persona") or None,
            "valor": None,
            "fecha_vencimiento": None,
        }
        if isinstance(datos.get("valor"), (int, float)) and datos["valor"] >= 0:
            nota["valor"] = int(datos["valor"])
        fecha = datos.get("fecha_vencimiento")
        if isinstance(fecha, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", fecha):
            nota["fecha_vencimiento"] = fecha
        logger.info(
            "nota interpretada tipo=%s persona=%s valor=%s con_fecha=%s cuaderno=%s",
            nota["tipo"], nota["persona"], nota["valor"],
            bool(nota["fecha_vencimiento"]), cuaderno[:8],
        )
        return nota
    raise ErrorApi(502, "PROVEEDOR_INDISPONIBLE", "No pudimos interpretar la nota; intenta de nuevo.")


def _nota_publica(item):
    nota = {
        "nota_id": item["nota_id"],
        "tipo": item.get("tipo"),
        "detalle": item.get("detalle"),
        "estado": item.get("estado"),
        "creado_en": item.get("creado_en"),
        "origen": item.get("origen"),
    }
    if item.get("persona"):
        nota["persona"] = item["persona"]
    if item.get("valor") is not None:
        nota["valor"] = int(item["valor"])
    if item.get("fecha_vencimiento"):
        nota["fecha_vencimiento"] = item["fecha_vencimiento"]
    return nota


def _guardar_borrador(cuaderno, campos, origen, nota_id=None, detalle_original=None):
    ahora = int(time.time())
    nota_id = nota_id or f"{ahora}#{uuid.uuid4()}"
    detalle = campos.get("detalle") or detalle_original or ""
    item = {
        "usuario_id": cuaderno,
        "nota_id": nota_id,
        "tipo": campos["tipo"],
        "detalle": detalle[:MAX_TEXTO],
        "estado": "borrador",
        "creado_en": datetime.now(timezone.utc).isoformat(),
        "origen": origen,
        "expira_en": ahora + TTL_SEGUNDOS,
    }
    for campo in ("persona", "valor", "fecha_vencimiento"):
        if campos.get(campo) is not None:
            item[campo] = campos[campo]
    _notas.put_item(Item=item)
    logger.info("borrador guardado %s", nota_id)
    return _nota_publica(item)


def _post_nota_texto(cuaderno, cuerpo, cabeceras):
    texto = (cuerpo.get("texto") or "").strip()
    if not texto:
        raise ErrorApi(400, "TEXTO_VACIO", "La nota no puede estar vacia.")
    if len(texto) > MAX_TEXTO:
        _log_advertencia(cuaderno, "texto muy largo")
        raise ErrorApi(400, "TEXTO_MUY_LARGO", "La nota supera los 500 caracteres.")
    logger.debug("nota de texto recibida cuaderno=%s texto=%s", cuaderno[:8], texto)
    _consumir_contadores_de_nota(cuaderno, cabeceras)
    campos = _extraer_con_bedrock(cuaderno, texto)
    return _respuesta(200, _guardar_borrador(cuaderno, campos, "texto", detalle_original=texto))


def _post_nota_audio(cuaderno, cuerpo, cabeceras):
    formato = cuerpo.get("formato")
    if formato not in FORMATOS_AUDIO:
        _log_advertencia(cuaderno, f"formato no soportado: {formato!r}")
        raise ErrorApi(400, "FORMATO_NO_SOPORTADO", "Formato de audio no soportado.")
    duracion = cuerpo.get("duracion_seg")
    if not isinstance(duracion, (int, float)) or duracion <= 0:
        raise ErrorApi(400, "DURACION_INVALIDA", "Falta la duracion del audio.")
    if duracion > MAX_DURACION_AUDIO:
        _log_advertencia(cuaderno, "audio demasiado largo")
        raise ErrorApi(400, "AUDIO_MUY_LARGO", "El audio supera los 60 segundos.")
    audio_base64 = cuerpo.get("audio_base64")
    if not isinstance(audio_base64, str) or not audio_base64:
        raise ErrorApi(400, "AUDIO_FALTANTE", "Falta el audio de la nota.")
    try:
        contenido = base64.b64decode(audio_base64, validate=True)
    except Exception:
        raise ErrorApi(400, "AUDIO_MAL_CODIFICADO", "El audio viene mal codificado.")
    if len(contenido) > MAX_BYTES_AUDIO:
        _log_advertencia(cuaderno, "payload grande")
        raise ErrorApi(413, "PAYLOAD_GRANDE", "El audio supera los 4 MB.")
    _consumir_contadores_de_nota(cuaderno, cabeceras)

    media_formato, extension, content_type = FORMATOS_AUDIO[formato]
    job_id = str(uuid.uuid4())

    try:
        transcription.subir_y_lanzar(
            BUCKET_AUDIO, cuaderno, job_id,
            contenido, media_formato, extension, content_type,
        )
    except ClientError as exc:
        if transcription.es_error_fatal(exc):
            # Transcribe no disponible (SCP u otro bloqueo) -> fallback sincrono con Groq Whisper
            logger.warning(
                "transcribe no disponible, usando groq whisper cuaderno=%s", cuaderno[:8]
            )
            try:
                texto = transcription.transcribir_con_groq(contenido, extension)
            except Exception as exc_whisper:
                logger.error(
                    "groq whisper fallo cuaderno=%s: %s", cuaderno[:8], type(exc_whisper).__name__
                )
                raise ErrorApi(502, "PROVEEDOR_INDISPONIBLE", "No pudimos transcribir el audio; intenta de nuevo.")
            if not texto:
                raise ErrorApi(502, "TRANSCRIPCION_VACIA", "El audio no contenia texto reconocible.")
            campos = _extraer_con_bedrock(cuaderno, texto)
            return _respuesta(200, _guardar_borrador(cuaderno, campos, "audio", detalle_original=texto))
        raise

    _notas.put_item(
        Item={
            "usuario_id": cuaderno,
            "nota_id": f"job#{job_id}",
            "estado": "procesando",
            "creado_en": datetime.now(timezone.utc).isoformat(),
            "expira_en": int(time.time()) + TTL_SEGUNDOS,
        }
    )
    logger.info("trabajo de transcripcion iniciado %s (%d bytes)", job_id, len(contenido))
    return _respuesta(202, {"job_id": job_id})



def _get_transcripcion(cuaderno, job_id):
    item = _notas.get_item(
        Key={"usuario_id": cuaderno, "nota_id": f"job#{job_id}"}
    ).get("Item")
    if not item:
        raise ErrorApi(404, "TRANSCRIPCION_NO_ENCONTRADA", "Ese trabajo de audio no existe.")
    borrador_id = item.get("borrador_id")
    if borrador_id:
        nota = _notas.get_item(
            Key={"usuario_id": cuaderno, "nota_id": borrador_id}
        ).get("Item")
        if nota:
            return _respuesta(200, {"estado": "completado", "nota": _nota_publica(nota)})

    trabajo = transcription.estado_job(job_id)
    estado_trabajo = trabajo["TranscriptionJobStatus"]
    if estado_trabajo in ("QUEUED", "IN_PROGRESS"):
        return _respuesta(200, {"estado": "en_progreso"})
    if estado_trabajo != "COMPLETED":
        logger.error("transcripcion fallida (estado=%s) para el trabajo %s", estado_trabajo, job_id)
        raise ErrorApi(502, "TRANSCRIPCION_FALLIDA", "No pudimos transcribir el audio; intenta de nuevo.")

    texto = transcription.texto_de_uri(trabajo["Transcript"]["TranscriptFileUri"])
    logger.debug("transcripcion cruda: %s", texto)

    # Idempotencia atomica: solo la invocacion que gana la condicion crea el borrador.
    nota_id = f"{int(time.time())}#{uuid.uuid4()}"
    try:
        _notas.update_item(
            Key={"usuario_id": cuaderno, "nota_id": f"job#{job_id}"},
            UpdateExpression="SET borrador_id = :b",
            ConditionExpression=Attr("borrador_id").not_exists(),
            ExpressionAttributeValues={":b": nota_id},
        )
    except ClientError as exc:
        if "ConditionalCheckFailedException" in str(exc):
            item = _notas.get_item(
                Key={"usuario_id": cuaderno, "nota_id": f"job#{job_id}"}
            ).get("Item")
            borrador_id = (item or {}).get("borrador_id")
            if borrador_id:
                nota = _notas.get_item(
                    Key={"usuario_id": cuaderno, "nota_id": borrador_id}
                ).get("Item")
                if nota:
                    return _respuesta(200, {"estado": "completado", "nota": _nota_publica(nota)})
            return _respuesta(200, {"estado": "en_progreso"})
        raise

    try:
        campos = _extraer_con_bedrock(cuaderno, texto)
        nota = _guardar_borrador(cuaderno, campos, "audio", nota_id=nota_id, detalle_original=texto)
    except ErrorApi:
        # devolvemos el candado para que un polling posterior reintente la extraccion
        _notas.update_item(
            Key={"usuario_id": cuaderno, "nota_id": f"job#{job_id}"},
            UpdateExpression="REMOVE borrador_id",
        )
        raise
    return _respuesta(200, {"estado": "completado", "nota": nota})


def _get_notas(cuaderno, event=None):
    # Paginación: el cliente envía ?cursor=<last_nota_id> para la siguiente página
    PAGE_SIZE = 20
    params = event.get("queryStringParameters") or {} if event else {}
    cursor = params.get("cursor")

    kwargs = {
        "KeyConditionExpression": Key("usuario_id").eq(cuaderno),
        "ScanIndexForward": False,
        "Limit": PAGE_SIZE + 10,  # margen para filtrar jobs y eliminados
        "FilterExpression": Attr("estado").is_in(["borrador", "activo", "resuelto"]),
    }

    # Si viene cursor, arrancar desde ahí
    if cursor:
        kwargs["ExclusiveStartKey"] = {
            "usuario_id": cuaderno,
            "nota_id": cursor,
        }

    todas = []
    ultimo_key = None

    # Iterar hasta llenar la página o agotar resultados
    while len(todas) < PAGE_SIZE:
        respuesta = _notas.query(**kwargs)
        items = [
            i for i in respuesta.get("Items", [])
            if not i["nota_id"].startswith("job#")
        ]
        todas.extend(items)
        ultimo_key = respuesta.get("LastEvaluatedKey")

        if not ultimo_key:
            break  # no hay más datos
        # siguiente iteración desde donde quedó
        kwargs["ExclusiveStartKey"] = ultimo_key
        kwargs["Limit"] = PAGE_SIZE + 10

    # Cortar exactamente al tamaño de página
    pagina = todas[:PAGE_SIZE]
    # El cursor para la siguiente página es el nota_id del último item devuelto
    siguiente_cursor = pagina[-1]["nota_id"] if len(todas) > PAGE_SIZE else None

    return _respuesta(200, {
        "notas": [_nota_publica(i) for i in pagina],
        "siguiente_cursor": siguiente_cursor,
        "total_pagina": len(pagina),
    })


def _get_vence_hoy(cuaderno, cabeceras):
    respuesta = _notas.query(
        IndexName="por-fecha-vencimiento",
        KeyConditionExpression=Key("fecha_vencimiento").eq(_fecha_local(cabeceras))
        & Key("usuario_id").eq(cuaderno),
        FilterExpression=Attr("estado").eq("activo"),
    )
    notas = [_nota_publica(i) for i in respuesta.get("Items", [])]
    return _respuesta(200, {"notas": notas})


def _post_pregunta(cuaderno, cuerpo, cabeceras):
    texto = (cuerpo.get("texto") or "").strip()
    if not texto:
        raise ErrorApi(400, "PREGUNTA_VACIA", "La pregunta no puede estar vacia.")
    if len(texto) > MAX_PREGUNTA:
        _log_advertencia(cuaderno, "pregunta muy larga")
        raise ErrorApi(400, "PREGUNTA_MUY_LARGA", "La pregunta supera los 300 caracteres.")
    _consumir_contador(
        cuaderno,
        f"preguntas#{cuaderno}#{_fecha_local(cabeceras)}",
        TOPE_PREGUNTAS,
        "LIMITE_PREGUNTAS",
        "Ya hiciste tus preguntas de hoy.",
    )
    respuesta = _notas.query(
        KeyConditionExpression=Key("usuario_id").eq(cuaderno),
        ScanIndexForward=False,
        Limit=50,
        FilterExpression=Attr("estado").eq("activo"),
    )
    activas = [
        i for i in respuesta.get("Items", []) if not i["nota_id"].startswith("job#")
    ]
    if not activas:
        return _respuesta(200, {"respuesta": "Todavia no tienes notas confirmadas que consultar."})
    contexto = "\n".join(
        "- "
        + f"{i.get('tipo')}: {i.get('persona') or 'sin persona'}; "
        + f"{i.get('detalle') or ''}"
        + (f"; valor {int(i['valor'])}" if i.get("valor") is not None else "")
        + (f"; vence {i['fecha_vencimiento']}" if i.get("fecha_vencimiento") else "")
        for i in activas
    )
    sistema, mensaje = prompts.responder_pregunta(texto, contexto)
    try:
        texto_respuesta = llm.converse(sistema, mensaje).strip()
    except Exception as exc:
        logger.error("llm fallo respondiendo pregunta proveedor=%s cuaderno=%s: %s", llm.PROVIDER, cuaderno[:8], type(exc).__name__)
        raise ErrorApi(502, "PROVEEDOR_INDISPONIBLE", "No pudimos responder ahora; intenta de nuevo.")
    logger.debug("respuesta llm cuaderno=%s respuesta=%s", cuaderno[:8], texto_respuesta)
    return _respuesta(200, {"respuesta": texto_respuesta})


def _patch_nota(cuaderno, nota_id, cuerpo):
    nota_id = unquote(nota_id)
    accion = cuerpo.get("accion")
    item = _notas.get_item(
        Key={"usuario_id": cuaderno, "nota_id": nota_id}
    ).get("Item")
    if not item or item["nota_id"].startswith("job#"):
        raise ErrorApi(404, "NOTA_NO_ENCONTRADA", "Esa nota no existe.")

    # ── editar ────────────────────────────────────────────────────────
    if accion == "editar":
        if item.get("estado") not in ("borrador", "activo"):
            raise ErrorApi(409, "ACCION_INVALIDA", "Solo se pueden editar notas en borrador o activas.")

        expresion_parts = []
        valores = {}
        eliminar = []

        # tipo
        tipo = cuerpo.get("tipo")
        if tipo is not None:
            if tipo not in TIPOS_NOTA:
                raise ErrorApi(400, "TIPO_INVALIDO", "Tipo debe ser me_deben, debo o recordatorio.")
            expresion_parts.append("tipo = :tipo")
            valores[":tipo"] = tipo

        # detalle
        detalle = cuerpo.get("detalle")
        if detalle is not None:
            detalle = str(detalle).strip()
            if not detalle:
                raise ErrorApi(400, "DETALLE_VACIO", "El detalle no puede estar vacio.")
            expresion_parts.append("detalle = :detalle")
            valores[":detalle"] = detalle[:MAX_TEXTO]

        # persona
        if "persona" in cuerpo:
            persona = cuerpo["persona"]
            if persona:
                expresion_parts.append("persona = :persona")
                valores[":persona"] = str(persona)
            else:
                eliminar.append("persona")

        # valor
        if "valor" in cuerpo:
            valor = cuerpo["valor"]
            if valor is not None and isinstance(valor, (int, float)) and not isinstance(valor, bool) and valor >= 0:
                expresion_parts.append("valor = :valor")
                valores[":valor"] = int(valor)
            else:
                eliminar.append("valor")

        # fecha_vencimiento
        if "fecha_vencimiento" in cuerpo:
            fecha = cuerpo["fecha_vencimiento"]
            if fecha and isinstance(fecha, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", fecha):
                try:
                    datetime.strptime(fecha, "%Y-%m-%d")
                    expresion_parts.append("fecha_vencimiento = :fecha")
                    valores[":fecha"] = fecha
                except ValueError:
                    raise ErrorApi(400, "FECHA_INVALIDA", "Formato de fecha invalido.")
            else:
                eliminar.append("fecha_vencimiento")

        if not expresion_parts and not eliminar:
            raise ErrorApi(400, "SIN_CAMBIOS", "No se enviaron campos para editar.")

        expresion = ""
        if expresion_parts:
            expresion += "SET " + ", ".join(expresion_parts)
        if eliminar:
            expresion += (" " if expresion else "") + "REMOVE " + ", ".join(eliminar)

        kwargs_update = dict(
            Key={"usuario_id": cuaderno, "nota_id": nota_id},
            UpdateExpression=expresion,
            ConditionExpression=Attr("estado").is_in(["borrador", "activo"]),
            ReturnValues="ALL_NEW",
        )
        if valores:
            kwargs_update["ExpressionAttributeValues"] = valores
        try:
            actualizada = _notas.update_item(**kwargs_update)["Attributes"]
        except ClientError as exc:
            if "ConditionalCheckFailedException" in str(exc):
                raise ErrorApi(409, "ACCION_INVALIDA", "La nota ya no es editable.")
            raise

        logger.info("nota %s editada campos=%s cuaderno=%s", nota_id, list(expresion_parts), cuaderno[:8])
        return _respuesta(200, _nota_publica(actualizada))

    # ── confirmar / resolver / eliminar ───────────────────────────────
    if accion == "confirmar":
        esperado, destino = "borrador", "activo"
    elif accion == "resolver":
        esperado, destino = "activo", "resuelto"
    elif accion == "eliminar":
        esperado, destino = None, "eliminado"
    else:
        raise ErrorApi(400, "ACCION_DESCONOCIDA", "Accion no reconocida.")
    expresion = "SET estado = :nuevo"
    valores = {":nuevo": destino}
    condicion = Attr("estado").exists()
    if esperado:
        condicion = Attr("estado").eq(esperado)
        if accion == "confirmar":
            expresion += " REMOVE expira_en"
    try:
        actualizada = _notas.update_item(
            Key={"usuario_id": cuaderno, "nota_id": nota_id},
            UpdateExpression=expresion,
            ConditionExpression=condicion,
            ExpressionAttributeValues=valores,
            ReturnValues="ALL_NEW",
        )["Attributes"]
    except ClientError as exc:
        if "ConditionalCheckFailedException" in str(exc):
            raise ErrorApi(409, "ACCION_INVALIDA", "Esa accion no aplica al estado actual de la nota.")
        raise
    logger.info("nota %s -> %s por accion %s", nota_id, destino, accion)
    return _respuesta(200, _nota_publica(actualizada))


def _despachar(event):
    metodo = event["requestContext"]["http"]["method"].upper()

    # Responder preflight CORS antes de validar cuaderno
    if metodo == "OPTIONS":
        return _respuesta(200, {})

    cuaderno = _cuaderno(event)
    cabeceras = event.get("headers") or {}
    # el catch-all ANY /{proxy+} entrega la ruta real en pathParameters.proxy,
    # sin el prefijo del stage que si llevan rawPath y requestContext.http.path
    ruta_proxy = (event.get("pathParameters") or {}).get("proxy") or ""
    segmentos = [unquote(s) for s in ruta_proxy.split("/") if s]
    cuerpo = _cuerpo(event)
    logger.debug("payload recibido: %s", event.get("body"))

    if metodo == "POST" and segmentos == ["notas"]:
        return _post_nota_texto(cuaderno, cuerpo, cabeceras)
    if metodo == "POST" and segmentos == ["notas", "audio"]:
        return _post_nota_audio(cuaderno, cuerpo, cabeceras)
    if metodo == "GET" and segmentos == ["notas"]:
        return _get_notas(cuaderno, event)
    if metodo == "GET" and segmentos == ["vence-hoy"]:
        return _get_vence_hoy(cuaderno, cabeceras)
    if metodo == "GET" and len(segmentos) == 2 and segmentos[0] == "transcripcion":
        return _get_transcripcion(cuaderno, unquote(segmentos[1]))
    if metodo == "POST" and segmentos == ["preguntas"]:
        return _post_pregunta(cuaderno, cuerpo, cabeceras)
    if metodo == "PATCH" and len(segmentos) == 2 and segmentos[0] == "notas":
        return _patch_nota(cuaderno, unquote(segmentos[1]), cuerpo)
    raise ErrorApi(404, "RUTA_INVALIDA", "Esa ruta no existe.")


def lambda_handler(event, context):
    try:
        return _despachar(event)
    except ErrorApi as exc:
        return _error(exc.status, exc.codigo, exc.mensaje)
    except ClientError as exc:
        request_id = getattr(context, "aws_request_id", "-")
        logger.error("fallo de AWS (%s): %s", request_id, exc)
        return _error(500, "ERROR_INTERNO", "Algo fallo de nuestro lado.")
    except Exception as exc:  # nunca filtrar contenido de la nota al log
        request_id = getattr(context, "aws_request_id", "-")
        logger.error("fallo inesperado (%s): %s", request_id, type(exc).__name__)
        return _error(500, "ERROR_INTERNO", "Algo fallo de nuestro lado.")
