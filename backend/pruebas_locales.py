"""Humo local del handler: rutas de validacion que no tocan AWS.

Correlo con:  python pruebas_locales.py
"""

import json
import os
import uuid

# entorno local antes de importar el handler (en la Lambda llegan de Terraform)
os.environ.setdefault("TABLA_NOTAS", "anotalo-notas")
os.environ.setdefault("TABLA_CONTADORES", "anotalo-contadores")
os.environ.setdefault("BUCKET_AUDIO", "anotalo-audio-local")
os.environ.setdefault("MODELO_BEDROCK", "us.amazon.nova-micro-v1:0")
os.environ.setdefault("MODELO_FALLBACK", "us.amazon.nova-lite-v1:0")

from handler import lambda_handler

CUADERNO = str(uuid.uuid4())


def evento(metodo, ruta, cuerpo=None, con_cabecera=True):
    # pathParameters.proxy es lo que usa el handler para despachar
    # (en la Lambda real lo pone API Gateway sin el prefijo del stage)
    proxy = ruta.lstrip("/")
    return {
        "rawPath": f"/prod/{proxy}",
        "pathParameters": {"proxy": proxy} if proxy else {},
        "requestContext": {"http": {"method": metodo}},
        "headers": {"x-cuaderno-id": CUADERNO} if con_cabecera else {},
        "body": json.dumps(cuerpo) if cuerpo is not None else None,
    }


CASOS = [
    ("sin cabecera", evento("POST", "/notas", {"texto": "hola"}, con_cabecera=False), 400, "CUADERNO_INVALIDO"),
    ("cabecera no uuid", evento("POST", "/notas", {"texto": "hola"}), 400, "CUADERNO_INVALIDO"),
    ("texto vacio", evento("POST", "/notas", {"texto": "   "}), 400, "TEXTO_VACIO"),
    ("sin cuerpo", evento("POST", "/notas"), 400, "TEXTO_VACIO"),
    ("texto largo", evento("POST", "/notas", {"texto": "a" * 501}), 400, "TEXTO_MUY_LARGO"),
    ("formato audio invalido", evento("POST", "/notas/audio", {"formato": "aac", "duracion_seg": 5, "audio_base64": "AA=="}), 400, "FORMATO_NO_SOPORTADO"),
    ("audio largo", evento("POST", "/notas/audio", {"formato": "webm", "duracion_seg": 61, "audio_base64": "AA=="}), 400, "AUDIO_MUY_LARGO"),
    ("audio sin base64", evento("POST", "/notas/audio", {"formato": "webm", "duracion_seg": 5, "audio_base64": "!!!"}), 400, "AUDIO_MUY_LARGO"),
    ("pregunta vacia", evento("POST", "/preguntas", {"texto": " "}), 400, "PREGUNTA_VACIA"),
    ("pregunta larga", evento("POST", "/preguntas", {"texto": "b" * 301}), 400, "PREGUNTA_MUY_LARGA"),
    ("ruta desconocida", evento("GET", "/otra-cosa"), 404, "RUTA_INVALIDA"),
]

fallos = 0
for nombre, ev, status_esperado, codigo_esperado in CASOS:
    if nombre == "cabecera no uuid":
        ev["headers"]["x-cuaderno-id"] = "no-soy-uuid"
    resultado = lambda_handler(ev, None)
    cuerpo = json.loads(resultado["body"])
    codigo = (cuerpo.get("error") or {}).get("codigo")
    ok = resultado["statusCode"] == status_esperado and codigo == codigo_esperado
    fallos += 0 if ok else 1
    print(f"{'ok ' if ok else 'FALLO'} {nombre}: {resultado['statusCode']} {codigo}")

print("resultado:", "todos pasaron" if fallos == 0 else f"{fallos} fallos")
raise SystemExit(1 if fallos else 0)
