# Anótalo

App web donde cualquier persona registra, por voz o por texto, lo que necesita recordar: a quién le debe, quién le debe a usted, y pendientes con fecha. Sin crear cuenta: cada persona tiene su propio cuaderno, identificado por su navegador.

Construido para el [Hackathon AWS de Código Facilito](https://codigofacilito.com/aws/hackathon).

## El problema

Mucha gente anota sus cuentas y pendientes a mano, en un cuaderno o de memoria. Anótalo reemplaza ese cuaderno: se habla o se escribe en lenguaje natural ("le presté 50 mil a Juan, me paga el viernes") y la app entiende, guarda y después responde preguntas ("¿cuánto me debe Juan?").

## Cómo funciona

1. La persona abre la web, graba un audio o escribe una nota.
2. La API valida los límites y consume el contador diario antes de gastar Transcribe o el LLM. Si es texto sigue directo; si es audio, la Lambda lo sube a S3 y arranca un trabajo de Transcribe, y el frontend consulta el estado hasta tener el texto.
3. El LLM extrae: tipo de nota (me deben / debo / recordatorio), persona, detalle, valor y fecha, y la nota queda guardada como borrador.
4. La persona confirma o descarta el borrador (PATCH): confirmarla la pasa a `activo`; los borradores sin confirmar expiran solos a las 24 horas por TTL.
5. Al abrir la app, muestra lo que vence hoy y responde preguntas sobre los pendientes guardados.

## Arquitectura y servicios de AWS

```
Navegador → API Gateway → Lambda → S3 / Transcribe / Bedrock → DynamoDB
```

| # | Servicio | Para qué |
|---|---|---|
| 1 | **Amazon DynamoDB** | Notas de cada persona y contadores de límites diarios |
| 2 | **IAM** | Rol de ejecución de la Lambda con permisos acotados |
| 3 | **AWS Lambda** | Backend: texto, audio, LLM, DynamoDB |
| 4 | **Amazon S3** | Audio temporal mientras Transcribe lo procesa (TTL 1 día) |
| 5 | **Amazon Transcribe** | Convierte nota de voz en texto |
| 6 | **Amazon Bedrock** | Proveedor LLM primario (Nova Micro + fallback Nova Lite) |
| 7 | **Amazon API Gateway (HTTP API)** | Expone la Lambda por HTTPS con CORS restringido a los orígenes de Amplify |
| 8 | **AWS Amplify Hosting** | Publica la web estática |
| 9 | **Amazon CloudWatch** | Logs, métricas y alarmas |

## Estructura del repositorio

```
.
├── docs/
│   ├── arquitectura.png
│   └── arquitectura.md
├── infra/                        # Terraform
│   ├── main.tf
│   ├── dynamodb.tf
│   ├── iam.tf
│   ├── lambda.tf                 # empaqueta backend + dependencias en staging
│   ├── apigateway.tf             # HTTP API con CORS nativo (sin ruta OPTIONS)
│   ├── s3.tf
│   ├── cloudwatch.tf
│   ├── variables.tf              # region, topes diarios, config LLM
│   ├── outputs.tf
│   └── terraform.tfvars.example
├── backend/
│   ├── handler.py                # lambda_handler — orquestacion HTTP + DynamoDB
│   ├── llm.py                    # abstraccion de proveedor LLM (Bedrock/Groq/Gemini)
│   ├── prompts.py                # prompts de sistema para extraccion y preguntas
│   ├── transcription.py          # operaciones S3 + Transcribe
│   └── requirements.txt
├── scripts/
│   └── build_lambda.py           # arma el staging con codigo + dependencias Linux
├── tests/
│   ├── test_handler.py           # handler con AWS mockeado y LLM real
│   ├── test_extraccion.py        # 35 casos: valores, fechas, monedas, tipos
│   ├── prueba.py                 # prueba interactiva del LLM desde consola
│   ├── seed_pruebas.py           # inserta notas de prueba en DynamoDB
│   ├── pruebas_locales.py        # smoke tests de validacion sin desplegar
│   └── README.md
└── frontend/
    ├── src/
    │   ├── pages/index.astro
    │   └── components/
    ├── package.json              # astro ^5, tailwindcss ^4
    ├── astro.config.mjs
    └── .env.example
```

## Backend

### Modulos

| Módulo | Responsabilidad |
|---|---|
| `handler.py` | Despacho HTTP, DynamoDB, límites diarios, flujo de negocio |
| `llm.py` | Abstracción de proveedor LLM con fallback automático entre proveedores |
| `prompts.py` | Prompts de sistema para extracción de notas y respuesta de preguntas |
| `transcription.py` | Subida de audio a S3, lanzamiento y consulta de jobs de Transcribe |

### Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/notas` | Crea nota desde texto (LLM extrae campos) |
| `POST` | `/notas/audio` | Sube audio a S3 y arranca transcripción |
| `GET` | `/notas?cursor=<id>` | Lista notas paginadas (20 por página) |
| `GET` | `/vence-hoy` | Notas activas que vencen hoy |
| `GET` | `/transcripcion/{job_id}` | Estado del trabajo de transcripción |
| `POST` | `/preguntas` | Consulta al LLM sobre notas activas |
| `PATCH` | `/notas/{nota_id}` | Acciones: `confirmar`, `resolver`, `eliminar` |

### LLM y fallback entre proveedores

El módulo `llm.py` implementa un flujo de fallback en dos niveles:

```
Bedrock nova-micro
  └── ThrottlingException → Bedrock nova-lite
        └── AccessDeniedException / agotado → FALLBACK_PROVIDER (Groq / Gemini)
```

**Variables de entorno** (configuradas desde Terraform o `.env` local):

| Variable | Descripción | Default |
|---|---|---|
| `PROVIDER` | Proveedor primario | `bedrock` |
| `MODEL_NAME` | Modelo primario | `us.amazon.nova-micro-v1:0` |
| `MODEL_FALLBACK` | Segundo modelo Bedrock (errores transitorios) | `us.amazon.nova-lite-v1:0` |
| `FALLBACK_PROVIDER` | Proveedor de respaldo si Bedrock falla | _(vacío = sin respaldo)_ |
| `FALLBACK_MODEL_NAME` | Modelo del proveedor de respaldo | |
| `FALLBACK_API_KEY` | API key del proveedor de respaldo | |
| `LLM_MAX_TOKENS` | Límite de tokens de salida | `2000` |

Mientras Bedrock no esté habilitado en la cuenta (o como red de seguridad permanente), se configura Groq en `terraform.tfvars`:

```hcl
fallback_provider   = "groq"
fallback_model_name = "openai/gpt-oss-120b"
fallback_api_key    = "gsk_..."
```

### Extracción de notas (prompt)

El prompt entiende distintas formas de expresar valores y fechas en español:

**Valores:**
- Dígitos: `150000`, `150.000`, `150,000`
- Abreviaturas: `50 mil`, `80k`, `2 millones`, `1.5 millones`, `un millón y medio`
- Texto: `cincuenta mil`, `doscientos mil`, `un millón`

**Monedas:** ignora el símbolo o nombre de la moneda (COP, MXN, ARS, CLP, USD, PEN, VES) y extrae solo el número.

**Fechas relativas:**
- `mañana`, `esta semana jueves`, `el próximo viernes`
- `el lunes` cuando hoy es lunes → semana siguiente
- `fin de mes`, `el 20 de diciembre`, `2026-12-25`

El prompt incluye el día de semana de la fecha actual para que el modelo calcule correctamente sin ambigüedad.

### Paginación

```json
{
  "notas": [...],
  "siguiente_cursor": "1734567890#uuid-...",
  "total_pagina": 20
}
```

Cuando `siguiente_cursor` es `null` no hay más páginas.

## Modelo de datos (DynamoDB)

Tabla `notas`:

| Campo | Tipo | Para qué |
|---|---|---|
| `usuario_id` (PK) | String | UUID del navegador |
| `nota_id` (SK) | String | `timestamp#uuid` para orden descendente |
| `tipo` | String | `me_deben` / `debo` / `recordatorio` |
| `persona` | String? | Nombre asociado |
| `detalle` | String | Resumen procesado |
| `valor` | Number? | Monto numérico |
| `fecha_vencimiento` | String? | `YYYY-MM-DD` |
| `estado` | String | `borrador` / `activo` / `resuelto` / `eliminado` |
| `expira_en` | Number? | TTL solo en borradores (24h) |
| `creado_en` | String | ISO timestamp |
| `origen` | String | `texto` / `audio` / `seed` |

**GSI:** partición `fecha_vencimiento`, ordenamiento `usuario_id`. Lo usa `GET /vence-hoy`.

Tabla `contadores`: ítems `usuario#<id>#<fecha>`, `global#<fecha>`, `preguntas#<id>#<fecha>`.

## Límites y protección contra abuso

| Límite | Valor | Mecanismo |
|---|---|---|
| Notas por cuaderno/día | 20 | Escritura condicional DynamoDB |
| Preguntas por cuaderno/día | 30 | Escritura condicional DynamoDB |
| Notas globales/día | 200 | Escritura condicional DynamoDB |
| Texto por nota | 500 caracteres | HTML `maxlength` + validación JS + validación Lambda |
| Pregunta al LLM | 300 caracteres | HTML `maxlength` + validación JS + validación Lambda |
| Audio por nota | 10 MB (cliente) | Validación JS antes de codificar a base64 |
| Requests/seg globales | 10 req/s (burst 20) | Throttling en stage `prod` de API Gateway |
| `POST /notas` | 3 req/s (burst 8) | Throttling por ruta — llama al LLM |
| `POST /notas/audio` | 1 req/s (burst 3) | Throttling por ruta — Transcribe + LLM, la más cara |
| `POST /preguntas` | 2 req/s (burst 5) | Throttling por ruta — LLM directo |

Cuando se supera el throttling, API Gateway responde `429` sin invocar la Lambda ni gastar tokens.

### Protecciones en el frontend

- **XSS:** toda cadena del servidor se inserta en el DOM con `esc()`, que escapa `&`, `<`, `>`, `"` y `'`. Nunca se usa `innerHTML` con datos sin escapar.
- **Tipos de nota:** validados contra un `Set` de valores permitidos antes de enviar al backend.
- **IDs en rutas:** pasados por `encodeURIComponent` para prevenir path traversal.
- **UUID del cuaderno al pegar:** validado con regex estricto (`/^[0-9a-f]{8}-...-$/i`) antes de guardarlo en `localStorage`.
- **Base64 de audio:** convertido byte a byte con un bucle explícito, no con `String.fromCharCode(...array)`, para evitar desbordamiento del call stack con archivos grandes.

## Frontend

Construido en **Astro 5** con **Tailwind CSS v4** (salida estática).

| Sección | Descripción |
|---|---|
| **Inicio** | Nueva nota (texto/voz), pendientes de hoy, lista resumida |
| **Mis notas** | Lista completa con filtros, ordenamiento y paginación |
| **Preguntar** | Consulta en lenguaje natural a la IA sobre tus notas |

Funcionalidades: filtros por tipo, ordenamiento, paginación con caché local, modo oscuro con persistencia, mensajes de error por código de respuesta.

## Cómo levantar el proyecto

**Requisitos:** Node.js 20+, Python 3.12+, Terraform 1.9+.

**Frontend local:**

```bash
cd frontend
npm install
cp .env.example .env   # poner VITE_API_URL con la salida de terraform output api_url
npm run dev            # http://localhost:4321
```

**Backend (entorno local):**

```bash
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1   # Windows
source .venv/bin/activate    # macOS/Linux
pip install -r requirements.txt
```

Configurar `backend/.env`:

```env
PROVIDER=groq
MODEL_NAME=openai/gpt-oss-120b
API_KEY=gsk_...

# Opcional: proveedor de respaldo
FALLBACK_PROVIDER=
FALLBACK_MODEL_NAME=
FALLBACK_API_KEY=
```

**Infraestructura:**

```bash
cd infra
cp terraform.tfvars.example terraform.tfvars
# Editar: aws_region, fallback_provider, fallback_model_name, fallback_api_key, frontend_origins
terraform init && terraform plan && terraform apply
terraform output api_url
```

Terraform arma automáticamente el zip de la Lambda con `scripts/build_lambda.py` al detectar cambios en el backend o en `requirements.txt`. Instala las dependencias con wheels de Linux/Python 3.13 para compatibilidad con el runtime.

## Tests

```bash
cd tests

# Handler completo con AWS mockeado y LLM real (4 casos)
python test_handler.py

# Extraccion de valores, fechas y monedas (35 casos)
python test_extraccion.py

# Prueba interactiva desde consola
python prueba.py

# Insertar notas de prueba en DynamoDB
# UUID en: F12 → Application → Local Storage → anotalo_cuaderno
python seed_pruebas.py <cuaderno_id>
```

`test_extraccion.py` cubre:
- Valores en dígitos, abreviaturas (`50 mil`, `80k`, `2 millones`) y texto escrito (`cincuenta mil`, `un millón y medio`)
- Monedas de 8 países (COP, MXN, ARS, CLP, USD, PEN, VES)
- Fechas relativas: `mañana`, días de semana, `fin de mes`, fechas exactas
- Los tres tipos de nota
- Casos combinados

## Identidad sin cuenta

El frontend genera un UUID con `crypto.randomUUID()` al primer acceso, lo guarda en `localStorage` como `anotalo_cuaderno` y lo envía en la cabecera `x-cuaderno-id`. La Lambda lo usa como clave de partición — cada cuaderno ve solo sus notas. El UUID se puede compartir para acceder desde otro navegador.

## Pasos de construcción

- [x] Arquitectura — `docs/arquitectura.md`
- [x] Terraform — DynamoDB, IAM, S3, Lambda, API Gateway, CloudWatch
- [x] Backend modular — `handler`, `llm`, `prompts`, `transcription`
- [x] Fallback LLM — Bedrock primario → Groq/Gemini como respaldo configurable
- [x] Prompt mejorado — valores en texto y abreviaturas, fechas relativas con día de semana
- [x] Empaquetado automático — `scripts/build_lambda.py` con wheels Linux en Terraform
- [x] Frontend — Astro 5 + Tailwind v4, modo oscuro, filtros, paginación
- [x] Edición de notas desde la interfaz (modal con validación de campos)
- [x] Protecciones de seguridad — XSS, throttling por ruta, CORS restringido, validaciones en cliente
- [x] Tests — 35 casos de extracción + handler con AWS mockeado
- [ ] Despliegue en Amplify Hosting
- [ ] Video de demo

## Próximos pasos

- Notificaciones push (Web Push) para pendientes que vencen hoy
- App móvil nativa
