"""test_extraccion.py - Pruebas de extraccion de valor y fecha.

Llama directamente a llm + prompts sin pasar por el handler ni AWS.
Cubre:
  - Valores numericos en distintos formatos (digitos, abreviaturas, texto)
  - Monedas de distintos paises latinoamericanos
  - Fechas relativas con distintas redacciones
  - Tipos de nota (me_deben, debo, recordatorio)
  - Casos sin valor ni fecha
"""

import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv
load_dotenv(BACKEND / ".env")

import llm
import prompts

# Fecha fija para que los resultados sean reproducibles.
# 2026-12-14 es lunes.
HOY = "2026-12-14"


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _extraer(texto):
    sistema, mensaje = prompts.extraer_nota(texto, HOY)
    raw = llm.converse(sistema, mensaje)
    limpio = raw.strip()
    if limpio.startswith("```"):
        limpio = re.sub(r"^```[a-zA-Z]*\n?|```$", "", limpio).strip()
    return json.loads(limpio[limpio.find("{"):limpio.rfind("}") + 1])


def _caso(numero, descripcion, texto, checks):
    """
    checks: lista de (campo, valor_esperado)
    valor_esperado puede ser:
      - un valor exacto          -> se compara con ==
      - una funcion              -> se llama con el valor obtenido, debe retornar True
    """
    try:
        datos = _extraer(texto)
    except Exception as exc:
        print(f"\n[{numero}] {descripcion}")
        print(f"  FALLO  excepcion al extraer: {type(exc).__name__}: {exc}")
        return False

    print(f"\n[{numero}] {descripcion}")
    print(f"  texto  : {texto}")
    todos_ok = True
    for campo, esperado in checks:
        obtenido = datos.get(campo)
        if callable(esperado):
            paso = esperado(obtenido)
            etiqueta = f"fn({obtenido!r})"
        else:
            paso = obtenido == esperado
            etiqueta = f"{obtenido!r} (esperado {esperado!r})"
        simbolo = "OK   " if paso else "FALLO"
        print(f"  {simbolo}  {campo}: {etiqueta}")
        if not paso:
            todos_ok = False
    return todos_ok


# ------------------------------------------------------------------
# Suite
# ------------------------------------------------------------------

CASOS = [

    # ----------------------------------------------------------------
    # VALORES — formatos numericos
    # ----------------------------------------------------------------
    (
        "valor en digitos sin puntos",
        "Le presté 150000 pesos a Carlos",
        [("valor", 150000), ("tipo", "me_deben")],
    ),
    (
        "valor con punto como separador de miles",
        "Le presté 150.000 pesos a Carlos",
        [("valor", 150000)],
    ),
    (
        "valor con coma como separador de miles",
        "Le presté 150,000 pesos a Carlos",
        [("valor", 150000)],
    ),
    (
        "valor abreviado: mil",
        "le presté 50 mil a Juan",
        [("valor", 50000)],
    ),
    (
        "valor abreviado: k",
        "me debe 80k Pedro",
        [("valor", 80000)],
    ),
    (
        "valor abreviado: millon entero",
        "me deben 2 millones",
        [("valor", 2000000)],
    ),
    (
        "valor abreviado: millon con decimal",
        "me deben 1.5 millones",
        [("valor", 1500000)],
    ),
    (
        "valor abreviado: millon y medio",
        "me deben un millon y medio",
        [("valor", 1500000)],
    ),
    (
        "valor en texto simple",
        "me debe cincuenta mil pesos",
        [("valor", 50000)],
    ),
    (
        "valor en texto compuesto",
        "le presté doscientos mil pesos a Rosa",
        [("valor", 200000)],
    ),
    (
        "valor en texto con 'mil'",
        "debo cien mil a mi hermano",
        [("valor", 100000)],
    ),
    (
        "valor en texto 'un millon'",
        "me deben un millon de pesos",
        [("valor", 1000000)],
    ),
    (
        "sin valor mencionado",
        "tengo que llamar al banco el viernes",
        [("valor", None), ("tipo", "recordatorio")],
    ),

    # ----------------------------------------------------------------
    # MONEDAS de distintos paises (el modelo debe ignorar el simbolo
    # y devolver solo el numero)
    # ----------------------------------------------------------------
    (
        "pesos colombianos COP",
        "le presté COP 500000 a Maria",
        [("valor", 500000)],
    ),
    (
        "pesos mexicanos MXN",
        "me debe 2000 pesos mexicanos Luis",
        [("valor", 2000)],
    ),
    (
        "pesos argentinos ARS",
        "debo $AR 15000 a Gabriela",
        [("valor", 15000)],
    ),
    (
        "pesos chilenos CLP",
        "me deben 50000 pesos chilenos",
        [("valor", 50000)],
    ),
    (
        "dolares USD con simbolo",
        "le presté $200 dolares a Pedro",
        [("valor", 200)],
    ),
    (
        "dolares escritos",
        "me debe doscientos dolares Ana",
        [("valor", 200)],
    ),
    (
        "soles peruanos PEN",
        "debo 350 soles a Jorge",
        [("valor", 350)],
    ),
    (
        "bolivares venezolanos",
        "me deben 100 bolivares",
        [("valor", 100)],
    ),

    # ----------------------------------------------------------------
    # FECHAS — distintas redacciones
    # ----------------------------------------------------------------
    (
        "fecha: proximo viernes (hoy lunes)",
        "me lo devuelve el proximo viernes",
        # 2026-12-14 lunes -> viernes 2026-12-18
        [("fecha_vencimiento", "2026-12-18")],
    ),
    (
        "fecha: el lunes (hoy lunes = semana siguiente)",
        "me lo paga el lunes",
        # hoy es lunes -> siguiente lunes es 2026-12-21
        [("fecha_vencimiento", "2026-12-21")],
    ),
    (
        "fecha: manana",
        "me lo debe pagar manana",
        # 2026-12-14 -> 2026-12-15
        [("fecha_vencimiento", "2026-12-15")],
    ),
    (
        "fecha: esta semana jueves",
        "me paga este jueves",
        # 2026-12-14 lunes -> jueves 2026-12-17
        [("fecha_vencimiento", "2026-12-17")],
    ),
    (
        "fecha: fin de mes",
        "me lo debe pagar a fin de mes",
        # fin de diciembre -> 2026-12-31
        [("fecha_vencimiento", "2026-12-31")],
    ),
    (
        "fecha exacta escrita",
        "me lo devuelve el 20 de diciembre",
        [("fecha_vencimiento", "2026-12-20")],
    ),
    (
        "fecha exacta en formato ISO",
        "me lo devuelve el 2026-12-25",
        [("fecha_vencimiento", "2026-12-25")],
    ),
    (
        "sin fecha mencionada",
        "le presté plata a Roberto sin fecha",
        [("fecha_vencimiento", None)],
    ),

    # ----------------------------------------------------------------
    # TIPOS de nota
    # ----------------------------------------------------------------
    (
        "tipo: me_deben",
        "Carlos me debe 30000 pesos",
        [("tipo", "me_deben")],
    ),
    (
        "tipo: debo",
        "debo 15000 a mi vecino",
        [("tipo", "debo")],
    ),
    (
        "tipo: recordatorio sin deuda",
        "recordar renovar el seguro del carro el miercoles",
        [("tipo", "recordatorio"), ("valor", None)],
    ),

    # ----------------------------------------------------------------
    # CASOS COMBINADOS
    # ----------------------------------------------------------------
    (
        "combinado: valor en texto + fecha relativa + tipo debo",
        "debo cincuenta mil pesos a Pedro para el miercoles",
        [("valor", 50000), ("tipo", "debo"), ("fecha_vencimiento", "2026-12-16")],
    ),
    (
        "combinado: valor millones + persona + fecha exacta",
        "le presté dos millones a Sofia y me los devuelve el 31 de enero",
        [("valor", 2000000), ("persona", "Sofia"), ("fecha_vencimiento", "2027-01-31")],
    ),
    (
        "combinado: dolares + k + sin fecha",
        "me debe 5k dolares Juan sin fecha definida",
        [("valor", 5000), ("persona", "Juan"), ("fecha_vencimiento", None)],
    ),
]


# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------

if __name__ == "__main__":
    print("=" * 60)
    print("TEST EXTRACCION  -  valor, fecha, tipo, moneda")
    print(f"Proveedor : {os.environ.get('PROVIDER', 'bedrock')}")
    print(f"Modelo    : {os.environ.get('MODEL_NAME', '')}")
    print(f"Hoy fijo  : {HOY} (lunes)")
    print("=" * 60)

    resultados = []
    for i, (descripcion, texto, checks) in enumerate(CASOS, 1):
        resultados.append(_caso(i, descripcion, texto, checks))

    passed = sum(resultados)
    total  = len(resultados)
    fallidos = [i + 1 for i, r in enumerate(resultados) if not r]

    print(f"\n{'=' * 60}")
    print(f"RESULTADO: {passed}/{total} casos pasaron")
    if fallidos:
        print(f"Fallidos : casos {fallidos}")
    sys.exit(0 if passed == total else 1)
