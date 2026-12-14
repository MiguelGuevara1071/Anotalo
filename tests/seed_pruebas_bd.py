"""
Inserta notas de prueba directamente en DynamoDB.

Uso:
  python seed_pruebas.py <cuaderno_id>

El cuaderno_id lo encuentras en el navegador:
  F12 → Application → Local Storage → localhost:4321 → anotalo_cuaderno
"""

import sys
import time
import uuid
from datetime import datetime, timezone

import boto3

TABLA = "anotalo-notas"
REGION = "us-east-2"

NOTAS = [
    {
        "tipo": "me_deben",
        "persona": "Juan Pérez",
        "detalle": "Me debe 50 mil por el préstamo del lunes",
        "valor": 50000,
        "fecha_vencimiento": "2026-12-19",
        "estado": "activo",
    },
    {
        "tipo": "me_deben",
        "persona": "Carlos López",
        "detalle": "Me debe 120 mil de la cena del viernes",
        "valor": 120000,
        "fecha_vencimiento": "2026-12-25",
        "estado": "activo",
    },
    {
        "tipo": "me_deben",
        "persona": "María García",
        "detalle": "Me debe 30 mil por el taxi",
        "valor": 30000,
        "fecha_vencimiento": None,
        "estado": "activo",
    },
    {
        "tipo": "debo",
        "persona": "Banco",
        "detalle": "Factura de internet - Pagar antes del 20",
        "valor": 85000,
        "fecha_vencimiento": "2026-12-20",
        "estado": "activo",
    },
    {
        "tipo": "debo",
        "persona": "Luis Martínez",
        "detalle": "Le debo 200 mil por el mercado de la semana pasada",
        "valor": 200000,
        "fecha_vencimiento": "2026-12-30",
        "estado": "activo",
    },
    {
        "tipo": "debo",
        "persona": "Arriendo",
        "detalle": "Pagar arriendo del mes",
        "valor": 800000,
        "fecha_vencimiento": "2027-01-05",
        "estado": "activo",
    },
    {
        "tipo": "recordatorio",
        "persona": None,
        "detalle": "Comprar mercado - No olvidar la leche y el pan",
        "valor": None,
        "fecha_vencimiento": None,
        "estado": "activo",
    },
    {
        "tipo": "recordatorio",
        "persona": None,
        "detalle": "Llamar al médico para la cita del mes",
        "valor": None,
        "fecha_vencimiento": "2026-12-18",
        "estado": "activo",
    },
    {
        "tipo": "recordatorio",
        "persona": None,
        "detalle": "Renovar el SOAT del carro antes de que venza",
        "valor": None,
        "fecha_vencimiento": "2027-01-10",
        "estado": "activo",
    },
    {
        "tipo": "me_deben",
        "persona": "Pedro Ruiz",
        "detalle": "Me debe 75 mil de la apuesta del partido",
        "valor": 75000,
        "fecha_vencimiento": None,
        "estado": "resuelto",
    },
    {
        "tipo": "debo",
        "persona": "Ana Torres",
        "detalle": "Le debo 15 mil del parqueadero",
        "valor": 15000,
        "fecha_vencimiento": None,
        "estado": "borrador",
    },
]


def main():
    if len(sys.argv) < 2:
        print("Error: falta el cuaderno_id")
        print("Uso: python seed_pruebas.py <cuaderno_id>")
        print()
        print("Encuentra el cuaderno_id en el navegador:")
        print("  F12 → Application → Local Storage → localhost:4321 → anotalo_cuaderno")
        sys.exit(1)

    cuaderno = sys.argv[1].strip().lower()

    # Validar UUID
    try:
        uuid.UUID(cuaderno)
    except ValueError:
        print(f"Error: '{cuaderno}' no es un UUID válido")
        sys.exit(1)

    db = boto3.resource("dynamodb", region_name=REGION)
    tabla = db.Table(TABLA)

    print(f"\nInsertando {len(NOTAS)} notas para cuaderno: {cuaderno[:8]}...\n")

    insertadas = 0
    for nota in NOTAS:
        ahora = int(time.time()) - insertadas  # timestamps distintos para orden
        nota_id = f"{ahora}#{uuid.uuid4()}"

        item = {
            "usuario_id": cuaderno,
            "nota_id": nota_id,
            "tipo": nota["tipo"],
            "detalle": nota["detalle"],
            "estado": nota["estado"],
            "creado_en": datetime.now(timezone.utc).isoformat(),
            "origen": "seed",
        }

        if nota.get("persona"):
            item["persona"] = nota["persona"]
        if nota.get("valor") is not None:
            item["valor"] = nota["valor"]
        if nota.get("fecha_vencimiento"):
            item["fecha_vencimiento"] = nota["fecha_vencimiento"]

        # Las notas activas no tienen TTL (confirmadas)
        if nota["estado"] == "borrador":
            item["expira_en"] = ahora + 86400

        tabla.put_item(Item=item)
        tipo_icon = {"me_deben": "🤝", "debo": "💳", "recordatorio": "🔔"}.get(nota["tipo"], "📌")
        print(f"  ✓ [{nota['estado']:10}] {tipo_icon} {nota['detalle'][:50]}")
        insertadas += 1

    print(f"\n✅ {insertadas} notas insertadas correctamente.")
    print(f"\nAhora recarga la página en http://localhost:4321")


if __name__ == "__main__":
    main()
