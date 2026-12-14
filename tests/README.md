# Tests

Scripts de prueba separados del código de producción de la Lambda.

## `pruebas_locales.py`

Smoke tests del handler que validan rutas de error sin desplegar ni tocar AWS.

```bash
# Desde la raíz del proyecto
cd tests
..\backend\.venv\Scripts\Activate.ps1   # Windows
source ../backend/.venv/bin/activate    # macOS/Linux

python pruebas_locales.py
```

Verifica que el handler rechaza correctamente: sin cabecera, UUID inválido, texto vacío, texto largo, formatos de audio inválidos, pregunta vacía, ruta desconocida, etc.

## `seed_pruebas.py`

Inserta 11 notas de prueba directamente en DynamoDB para validar el frontend sin esperar a que Bedrock procese notas reales.

```bash
cd tests
..\backend\.venv\Scripts\Activate.ps1   # Windows
source ../backend/.venv/bin/activate    # macOS/Linux

python seed_pruebas.py <cuaderno_id>
```

El `cuaderno_id` (UUID) se encuentra en el navegador:
`F12 → Application → Local Storage → http://localhost:4321 → anotalo_cuaderno`

Inserta notas de tipo:
- 🤝 **Me deben** × 3 (activas) + 1 (resuelta)
- 💳 **Debo** × 3 (activas) + 1 (borrador)
- 🔔 **Recordatorios** × 3 (activos)

Con distintas fechas de vencimiento y valores para probar los filtros y el ordenamiento.
