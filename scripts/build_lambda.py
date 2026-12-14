"""build_lambda.py - Construye el staging del zip de la Lambda.

Copia el codigo del backend y instala en el mismo directorio las
dependencias que el runtime administrado de Lambda NO incluye
(boto3 ya viene; groq y google-genai no).

Uso:
    python scripts/build_lambda.py [ruta_repo]

Escribe en infra/build/stage. Terraform empaqueta ese directorio.
"""

import subprocess
import shutil
import sys
from pathlib import Path

REPO = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
BACKEND = REPO / "backend"
STAGE = REPO / "infra" / "build" / "stage"

MODULOS = ["handler.py", "llm.py", "prompts.py", "transcription.py"]

# El runtime de Lambda ya incluye boto3/botocore y zoneinfo del SO.
# dotenv y tzdata son solo para pruebas locales.
EXCLUIR_REQUISITOS = {"boto3", "botocore", "python-dotenv", "tzdata"}


def requisitos_instalables():
    nombres = []
    for linea in (BACKEND / "requirements.txt").read_text().splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        nombre = linea.split("==")[0].split(">=")[0].split("<=")[0].strip()
        if nombre.lower() not in EXCLUIR_REQUISITOS:
            nombres.append(nombre)
    return nombres


def main():
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)

    for modulo in MODULOS:
        shutil.copy2(BACKEND / modulo, STAGE / modulo)

    requisitos = requisitos_instalables()
    print(f"instalando en el staging: {requisitos}")
    subprocess.check_call(
        [
            sys.executable, "-m", "pip", "install",
            "--quiet", "--disable-pip-version-check",
            "--target", str(STAGE),
            # wheels de Linux para el runtime de Lambda (python 3.13),
            # sin importar el Python/pip que ejecute este script.
            "--platform", "manylinux2014_x86_64",
            "--python-version", "3.13",
            "--implementation", "cp",
            "--only-binary=:all:",
            *requisitos,
        ]
    )
    # pip deja caches que engordan el zip sin utilidad.
    for cache in STAGE.rglob("__pycache__"):
        if cache.is_dir():
            shutil.rmtree(cache, ignore_errors=True)
    print(f"staging listo en {STAGE}")


if __name__ == "__main__":
    main()
