import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

import llm
import prompts

# ==========================================
# FECHA ACTUAL
# ==========================================

hoy = datetime.now(
    ZoneInfo("America/Bogota")
).date().isoformat()


# ==========================================
# PROCESAR JSON
# ==========================================

def json_de_texto(texto):
    limpio = texto.strip()
    if limpio.startswith("```"):
        limpio = re.sub(r"^```[a-zA-Z]*\n?|```$", "", limpio).strip()
    inicio = limpio.find("{")
    fin = limpio.rfind("}")
    if inicio == -1 or fin == -1:
        raise ValueError("El modelo no devolvio un objeto JSON")
    return json.loads(limpio[inicio:fin + 1])


# ==========================================
# EXTRAER INFORMACION DE LA NOTA
# ==========================================

def extraer_nota(texto):
    sistema, mensaje = prompts.extraer_nota(texto, hoy)
    contenido = llm.converse(sistema, mensaje)

    datos = json_de_texto(contenido)

    tipos_validos = {"me_deben", "debo", "recordatorio"}
    if datos.get("tipo") not in tipos_validos:
        raise ValueError("Tipo de nota no valido")
    if not datos.get("detalle"):
        raise ValueError("Falta el detalle de la nota")

    nota = {
        "tipo": datos["tipo"],
        "detalle": str(datos["detalle"])[:500],
        "persona": datos.get("persona") or None,
        "valor": None,
        "fecha_vencimiento": None,
    }

    valor = datos.get("valor")
    if (
        isinstance(valor, (int, float))
        and not isinstance(valor, bool)
        and valor >= 0
    ):
        nota["valor"] = int(valor)

    fecha = datos.get("fecha_vencimiento")
    if isinstance(fecha, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", fecha):
        try:
            datetime.strptime(fecha, "%Y-%m-%d")
            nota["fecha_vencimiento"] = fecha
        except ValueError:
            pass

    return nota


# ==========================================
# EJECUCION
# ==========================================

if __name__ == "__main__":

    print("=" * 50)
    print("ANOTALO - PRUEBA INDEPENDIENTE")
    print(f"Proveedor : {llm.PROVIDER}")
    print(f"Modelo    : {llm.MODEL_NAME}")
    print(f"Fecha     : {hoy}")
    print("=" * 50)

    texto = input("\nEscribe una nota: ").strip()

    if not texto:
        print("No ingresaste ninguna nota.")
        raise SystemExit(0)

    try:
        nota = extraer_nota(texto)
        print("\nRESULTADO JSON:")
        print(json.dumps(nota, indent=4, ensure_ascii=False))
    except Exception as e:
        print(f"\nERROR: {type(e).__name__}: {e}")
