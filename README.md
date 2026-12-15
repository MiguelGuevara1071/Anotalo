# Anótalo

![Astro](https://img.shields.io/badge/Astro-5-blueviolet?logo=astro&logoColor=white)
![Tailwind](https://img.shields.io/badge/Tailwind-v4-06B6D4?logo=tailwindcss&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![AWS Lambda](https://img.shields.io/badge/Lambda-FF9900?logo=awslambda&logoColor=white)
![DynamoDB](https://img.shields.io/badge/DynamoDB-4053D6?logo=amazondynamodb&logoColor=white)
![Terraform](https://img.shields.io/badge/Terraform-1.9-7B42BC?logo=terraform&logoColor=white)
![Amplify](https://img.shields.io/badge/Amplify_Hosting-FF9900?logo=awsamplify&logoColor=white)
![Bedrock](https://img.shields.io/badge/Amazon_Bedrock-232F3E?logo=amazonaws&logoColor=white)

App web para registrar deudas, préstamos y pendientes por voz o texto, sin crear cuenta. Cada persona tiene su propio cuaderno identificado por su navegador.

Construido para el [Hackathon AWS de Código Facilito](https://codigofacilito.com/aws/hackathon).

---

## El problema

Mucha gente lleva sus cuentas de memoria o en un cuaderno físico. Anótalo digitaliza ese cuaderno: se escribe o se graba en lenguaje natural ("le presté 50 mil a Juan, me paga el viernes") y la app entiende, clasifica y guarda. Después responde preguntas como "¿cuánto me debe Juan?".

---

## Arquitectura

![Arquitectura](docs/arquitectura.png)

```
Navegador → Amplify Hosting → API Gateway → Lambda → S3 / Transcribe / Bedrock → DynamoDB
```

| Servicio | Rol |
|---|---|
| **AWS Amplify Hosting** | Publicación del frontend estático — punto de entrada del usuario |
| **Amazon API Gateway (HTTP API)** | Entrada HTTPS con CORS restringido y throttling por ruta |
| **AWS Lambda** | Backend completo: validación, flujo de negocio, integración con LLM |
| **Amazon DynamoDB** | Notas y contadores de límites diarios |
| **Amazon S3** | Audio temporal durante la transcripción (TTL 1 día) |
| **Amazon Transcribe** | Convierte nota de voz en texto |
| **Amazon Bedrock** | LLM primario — Nova Micro con fallback a Nova Lite |
| **Amazon CloudWatch** | Logs de acceso, métricas y alarmas |
| **IAM** | Rol de ejecución de Lambda con permisos mínimos |

---

## Cómo funciona

1. El usuario escribe o graba una nota en lenguaje natural.
2. Si es texto, va directo al LLM. Si es audio, la Lambda lo sube a S3, arranca un job de Transcribe y el frontend consulta el estado hasta tener el texto.
3. El LLM extrae tipo (me deben / debo / recordatorio), persona, detalle, valor y fecha. La nota queda como **borrador**.
4. El usuario confirma el borrador para activarlo. Los borradores sin confirmar expiran en 24 horas por TTL.
5. La app muestra los pendientes que vencen hoy y responde preguntas sobre las notas activas.

### Identidad sin cuenta

Al primer acceso el frontend genera un UUID con `crypto.randomUUID()`, lo guarda en `localStorage` como `anotalo_cuaderno` y lo envía en la cabecera `x-cuaderno-id`. La Lambda lo usa como clave de partición — cada cuaderno ve solo sus propias notas. El UUID se puede compartir para acceder desde otro dispositivo.

---

## Backend

### Módulos

| Módulo | Responsabilidad |
|---|---|
| `handler.py` | Despacho HTTP, DynamoDB, límites diarios, flujo de negocio |
| `llm.py` | Abstracción de proveedor LLM con fallback automático |
| `prompts.py` | Prompts para extracción de notas y respuesta de preguntas |
| `transcription.py` | Subida a S3, lanzamiento y consulta de jobs de Transcribe |

### Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/notas` | Crea nota desde texto — el LLM extrae los campos |
| `POST` | `/notas/audio` | Sube audio a S3 y arranca transcripción |
| `GET` | `/notas?cursor=<id>` | Lista notas paginadas (20 por página) |
| `GET` | `/vence-hoy` | Notas activas que vencen hoy |
| `GET` | `/transcripcion/{job_id}` | Estado del job de transcripción |
| `POST` | `/preguntas` | Consulta al LLM sobre notas activas |
| `PATCH` | `/notas/{nota_id}` | Acciones: `confirmar`, `resolver`, `eliminar`, `editar` |

### LLM y fallback

```
Bedrock Nova Micro
  └── ThrottlingException → Bedrock Nova Lite
        └── AccessDeniedException / agotado → proveedor de respaldo (Groq / Gemini)
```

| Variable | Descripción | Default |
|---|---|---|
| `PROVIDER` | Proveedor primario | `bedrock` |
| `MODEL_NAME` | Modelo primario | `us.amazon.nova-micro-v1:0` |
| `MODEL_FALLBACK` | Segundo modelo Bedrock | `us.amazon.nova-lite-v1:0` |
| `FALLBACK_PROVIDER` | Proveedor de respaldo | _(vacío = sin respaldo)_ |
| `FALLBACK_MODEL_NAME` | Modelo del proveedor de respaldo | |
| `FALLBACK_API_KEY` | API key del proveedor de respaldo | |

---

## Modelo de datos (DynamoDB)

**Tabla `notas`:**

| Campo | Tipo | Descripción |
|---|---|---|
| `usuario_id` (PK) | String | UUID del navegador |
| `nota_id` (SK) | String | `timestamp#uuid` — ordena descendente |
| `tipo` | String | `me_deben` / `debo` / `recordatorio` |
| `persona` | String? | Nombre asociado |
| `detalle` | String | Texto procesado por el LLM |
| `valor` | Number? | Monto numérico |
| `fecha_vencimiento` | String? | `YYYY-MM-DD` |
| `estado` | String | `borrador` / `activo` / `resuelto` / `eliminado` |
| `expira_en` | Number? | TTL — solo en borradores (24 h) |
| `creado_en` | String | ISO timestamp |

**GSI:** partición `fecha_vencimiento`, ordenamiento `usuario_id`. Lo usa `GET /vence-hoy`.

**Tabla `contadores`:** ítems `usuario#<id>#<fecha>`, `global#<fecha>`, `preguntas#<id>#<fecha>`.

---

## Límites y seguridad

### Throttling en API Gateway

| Ruta | Rate | Burst | Motivo |
|---|---|---|---|
| Global | 10 req/s | 20 | Todas las rutas |
| `POST /notas` | 3 req/s | 8 | Llama al LLM |
| `POST /notas/audio` | 1 req/s | 3 | Transcribe + LLM |
| `POST /preguntas` | 2 req/s | 5 | LLM directo |

Cuando se supera el límite, API Gateway responde `429` sin invocar la Lambda ni gastar tokens.

### Límites de negocio

| Límite | Valor | Mecanismo |
|---|---|---|
| Notas por cuaderno/día | 20 | Escritura condicional DynamoDB |
| Preguntas por cuaderno/día | 30 | Escritura condicional DynamoDB |
| Notas globales/día | 200 | Escritura condicional DynamoDB |
| Texto por nota | 500 caracteres | `maxlength` HTML + validación JS + Lambda |
| Pregunta al LLM | 300 caracteres | `maxlength` HTML + validación JS + Lambda |
| Audio | 10 MB | Validación JS antes de codificar a base64 |

### Protecciones en el frontend

- **XSS:** todo contenido del servidor se escapa con `esc()` antes de insertarse en el DOM.
- **Tipos de nota:** validados contra un `Set` de valores permitidos.
- **IDs en rutas:** pasados por `encodeURIComponent`.
- **UUID del cuaderno:** validado con regex estricto antes de guardarse en `localStorage`.
- **CORS:** restringido a los orígenes de Amplify — no acepta `*`.

---

## Frontend

Construido con **Astro 5** y **Tailwind CSS v4** (salida estática).

| Sección | Descripción |
|---|---|
| **Inicio** | Nueva nota por texto o voz, pendientes de hoy, lista con ordenamiento |
| **Mis notas** | Lista completa con filtros por tipo, ordenamiento y paginación |
| **Preguntar** | Consulta en lenguaje natural a la IA sobre las notas activas |

### Capturas

| Modo claro | Modo oscuro |
|---|---|
| ![Modo claro](docs/modo_claro.png) | ![Modo oscuro](docs/modo_oscuro.png) |

| Móvil |
|---|
| ![Móvil](docs/movil.png) |

---

## Cómo levantar el proyecto

**Requisitos:** Node.js 20+, Python 3.12+, Terraform 1.9+.

**Frontend:**
```bash
cd frontend
npm install
cp .env.example .env        # agregar VITE_API_URL con la URL del API Gateway
npm run dev                 # http://localhost:4321
npm run build               # genera dist/ para desplegar
```

**Despliegue en Amplify Hosting:**
```bash
# 01. Inicializar proyecto frontend
aws amplifygen3 local init --type frontend

# 02. Ejecutar localmente
aws amplifygen3 local run

# 03. Desplegar
aws amplifygen3 deploy

# 04. Desplegar en producción
aws amplifygen3 deploy -e production
```

**Backend (local):**
```bash
cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**Infraestructura:**
```bash
cd infra
cp terraform.tfvars.example terraform.tfvars
# Completar: aws_region, fallback_api_key, frontend_origins
terraform init && terraform plan && terraform apply
terraform output api_url
```

Terraform empaqueta la Lambda automáticamente con `scripts/build_lambda.py` al detectar cambios en el backend.

---

## Tests

```bash
cd tests
python test_handler.py      # handler con AWS mockeado y LLM real (4 casos)
python test_extraccion.py   # casos: valores, fechas, monedas, tipos
python prueba.py            # prueba interactiva del LLM desde consola
```

---

## Estructura del repositorio

```
.
├── docs/                         # arquitectura y diagramas
├── infra/                        # Terraform
│   ├── apigateway.tf             # HTTP API, CORS, throttling por ruta
│   ├── lambda.tf                 # empaquetado automático
│   ├── dynamodb.tf
│   ├── cloudwatch.tf
│   ├── variables.tf
│   └── terraform.tfvars.example
├── backend/
│   ├── handler.py
│   ├── llm.py
│   ├── prompts.py
│   └── transcription.py
├── scripts/
│   └── build_lambda.py
├── tests/
└── frontend/
    └── src/
        ├── pages/index.astro
        └── components/
```

---

## Estado del proyecto

- [x] Infraestructura Terraform completa
- [x] Backend modular con fallback LLM
- [x] Frontend Astro 5 + Tailwind v4
- [x] Edición de notas desde la interfaz
- [x] Seguridad — throttling por ruta, CORS restringido, validaciones en cliente y servidor
- [x] Tests — casos de extracción + handler mockeado
- [x] Despliegue en Amplify Hosting
