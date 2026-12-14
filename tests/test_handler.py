"""test_handler.py - Prueba local de handler.py sin credenciales AWS.

Mockea DynamoDB, S3 y Transcribe para que el handler importe sin explotar,
y deja llm + prompts reales para verificar que la refactorizacion no rompio nada.

Casos cubiertos:
  1. POST /notas     -> extraccion de nota de texto  (llm + prompts reales)
  2. POST /preguntas -> respuesta sobre contexto vacio (sin LLM)
  3. Validaciones de payload (sin llamar al LLM)
"""

import json
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

# El codigo vive en ../backend; el test corre desde tests/
BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv

load_dotenv(BACKEND / ".env")

# ------------------------------------------------------------------
# 1. Importar modulos reales de boto3/botocore ANTES de mockear
# ------------------------------------------------------------------
import botocore
import botocore.config
import botocore.exceptions
import boto3.dynamodb.conditions  # necesario para Key() y Attr() en handler

# ------------------------------------------------------------------
# 2. Variables de entorno que handler.py exige al importarse
# ------------------------------------------------------------------
CUADERNO = str(uuid.uuid4())

os.environ.setdefault("TABLA_NOTAS",      "notas-test")
os.environ.setdefault("TABLA_CONTADORES", "contadores-test")
os.environ.setdefault("BUCKET_AUDIO",     "audio-test")
os.environ.setdefault("TZ_APP",           "America/Bogota")

# ------------------------------------------------------------------
# 3. Construir mock de boto3 y sustituirlo en sys.modules
# ------------------------------------------------------------------
_stored = {}

def _put_item(Item):
    _stored[Item["nota_id"]] = Item
    return {}

def _get_item(Key):
    item = _stored.get(Key.get("nota_id"))
    return {"Item": item} if item else {}

_mock_contadores = MagicMock()
_mock_contadores.update_item = MagicMock(return_value={})

_mock_notas = MagicMock()
_mock_notas.put_item.side_effect  = _put_item
_mock_notas.get_item.side_effect  = _get_item

_mock_dynamodb = MagicMock()
_mock_dynamodb.Table.side_effect = lambda name: (
    _mock_notas if "notas" in name.lower() else _mock_contadores
)

_mock_s3         = MagicMock()
_mock_transcribe = MagicMock()
_mock_bedrock    = MagicMock()

_mock_boto3 = MagicMock()
_mock_boto3.resource.return_value = _mock_dynamodb
_mock_boto3.client.side_effect = lambda svc, **kw: {
    "s3":              _mock_s3,
    "transcribe":      _mock_transcribe,
    "bedrock-runtime": _mock_bedrock,
}.get(svc, MagicMock())

# Preservar los submodulos reales que handler usa internamente
_mock_boto3.dynamodb.conditions = boto3.dynamodb.conditions

sys.modules["boto3"]                      = _mock_boto3
sys.modules["boto3.dynamodb"]             = _mock_boto3.dynamodb
sys.modules["boto3.dynamodb.conditions"]  = boto3.dynamodb.conditions

# ------------------------------------------------------------------
# 4. Importar handler (llm y prompts quedan reales)
# ------------------------------------------------------------------
import handler  # noqa: E402

# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _evento(metodo, ruta, cuerpo=None, cuaderno=CUADERNO):
    return {
        "requestContext": {"http": {"method": metodo}},
        "pathParameters": {"proxy": ruta},
        "headers": {
            "x-cuaderno-id": cuaderno,
            "x-fecha-local": datetime.now().date().isoformat(),
        },
        "body": json.dumps(cuerpo) if cuerpo else None,
        "queryStringParameters": None,
    }


def _ok(res, etiqueta):
    status = res.get("statusCode")
    body   = json.loads(res.get("body", "{}"))
    if status != 200:
        print(f"  FALLO  {etiqueta}  status={status}  body={body}")
        return False
    print(f"  OK     {etiqueta}")
    return True


def _fallo_esperado(res, status_esperado, etiqueta):
    status = res.get("statusCode")
    if status != status_esperado:
        print(f"  FALLO  {etiqueta}  esperaba {status_esperado}, obtuvo {status}")
        return False
    print(f"  OK     {etiqueta}")
    return True


# ------------------------------------------------------------------
# Casos
# ------------------------------------------------------------------

def caso_nota_texto():
    print("\n[1] POST /notas - extraccion de nota de texto (LLM real)")
    ev  = _evento("POST", "notas", {"texto": "Le presté 150000 pesos a Carlos y me los debe devolver el próximo viernes."})
    res = handler.lambda_handler(ev, MagicMock())
    if not _ok(res, "status 200"):
        return False
    nota = json.loads(res["body"])
    checks = [
        ("tipo",    nota.get("tipo")    == "me_deben",  nota.get("tipo")),
        ("persona", nota.get("persona") == "Carlos",    nota.get("persona")),
        ("valor",   nota.get("valor")   == 150000,      nota.get("valor")),
        ("fecha",   bool(nota.get("fecha_vencimiento")), nota.get("fecha_vencimiento")),
    ]
    todos_ok = True
    for campo, paso, valor in checks:
        simbolo = "OK" if paso else "FALLO"
        print(f"         {simbolo}  {campo}={valor!r}")
        if not paso:
            todos_ok = False
    return todos_ok


def caso_texto_vacio():
    print("\n[2] POST /notas - texto vacio debe dar 400")
    ev  = _evento("POST", "notas", {"texto": ""})
    res = handler.lambda_handler(ev, MagicMock())
    return _fallo_esperado(res, 400, "TEXTO_VACIO")


def caso_sin_cuaderno():
    print("\n[3] POST /notas - sin x-cuaderno-id debe dar 400")
    ev = _evento("POST", "notas", {"texto": "algo"})
    del ev["headers"]["x-cuaderno-id"]
    res = handler.lambda_handler(ev, MagicMock())
    return _fallo_esperado(res, 400, "CUADERNO_INVALIDO")


def caso_pregunta_sin_notas():
    print("\n[4] POST /preguntas - sin notas activas (sin LLM)")
    _mock_notas.query = MagicMock(return_value={"Items": []})
    ev  = _evento("POST", "preguntas", {"texto": "¿Cuánto me debe Carlos?"})
    res = handler.lambda_handler(ev, MagicMock())
    if not _ok(res, "status 200"):
        return False
    body = json.loads(res["body"])
    tiene = bool(body.get("respuesta"))
    print(f"         {'OK' if tiene else 'FALLO'}  respuesta={body.get('respuesta')!r}")
    return tiene


# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------

if __name__ == "__main__":
    print("=" * 55)
    print("TEST HANDLER  -  AWS mockeado, llm+prompts reales")
    print(f"Proveedor : {os.environ.get('PROVIDER', 'bedrock')}")
    print(f"Modelo    : {os.environ.get('MODEL_NAME', '')}")
    print("=" * 55)

    resultados = [
        caso_nota_texto(),
        caso_texto_vacio(),
        caso_sin_cuaderno(),
        caso_pregunta_sin_notas(),
    ]

    passed = sum(resultados)
    total  = len(resultados)
    print(f"\n{passed}/{total} casos pasaron")
    sys.exit(0 if passed == total else 1)
