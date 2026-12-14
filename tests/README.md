# Tests

Scripts de prueba separados del código de producción de la Lambda.
Todos corren desde esta carpeta con el venv del backend.

```bash
cd tests
..\backend\.venv\Scripts\Activate.ps1   # Windows
source ../backend/.venv/bin/activate    # macOS/Linux
```

---

## `test_handler.py`

Prueba el handler completo con AWS mockeado y el LLM real (Groq/Gemini/Bedrock según `.env`).

```bash
python test_handler.py
```

Cubre:
- `POST /notas` — extracción de nota de texto con LLM real (tipo, persona, valor, fecha)
- `POST /notas` texto vacío → 400
- `POST /notas` sin cabecera `x-cuaderno-id` → 400
- `POST /preguntas` sin notas activas → respuesta sin llamar al LLM

---

## `test_extraccion.py`

35 casos enfocados en la calidad del prompt: valores, fechas, monedas y tipos de nota.

```bash
python test_extraccion.py
```

Cubre:

**Valores (13 casos)**
- Dígitos planos, con punto y coma como separador de miles
- Abreviaturas: `50 mil`, `80k`, `2 millones`, `1.5 millones`, `un millón y medio`
- Texto escrito: `cincuenta mil`, `doscientos mil`, `un millón`
- Sin valor mencionado

**Monedas de 8 países (8 casos)**
COP, MXN, ARS, CLP, USD con símbolo, USD escrito, PEN (soles), VES (bolívares).
El modelo extrae solo el número, ignorando el símbolo o nombre de la moneda.

**Fechas relativas (8 casos)**
- `mañana`, día de semana relativo (`el viernes`, `el lunes` cuando hoy es lunes)
- `este jueves`, `fin de mes`
- Fecha exacta escrita (`el 20 de diciembre`) y en ISO (`2026-12-25`)
- Sin fecha

**Tipos y combinados (6 casos)**
- Los tres tipos: `me_deben`, `debo`, `recordatorio`
- Casos con valor en texto + fecha relativa + tipo juntos

---

## `prueba.py`

Prueba interactiva del LLM desde consola. Escribe una nota y muestra el JSON extraído.

```bash
python prueba.py
```

---

## `seed_pruebas.py`

Inserta 11 notas de prueba directamente en DynamoDB para validar el frontend sin esperar al LLM.

```bash
python seed_pruebas.py <cuaderno_id>
```

El `cuaderno_id` (UUID) se encuentra en:
`F12 → Application → Local Storage → http://localhost:4321 → anotalo_cuaderno`

Inserta:
- 🤝 **Me deben** × 3 (activas) + 1 (resuelta)
- 💳 **Debo** × 3 (activas) + 1 (borrador)
- 🔔 **Recordatorios** × 3 (activos)

---

## `pruebas_locales.py`

Smoke tests de validación de payloads sin desplegar ni tocar AWS ni el LLM.

```bash
python pruebas_locales.py
```

Verifica que el handler rechaza correctamente: sin cabecera, UUID inválido, texto vacío, texto largo, formatos de audio inválidos, pregunta vacía, ruta desconocida.
