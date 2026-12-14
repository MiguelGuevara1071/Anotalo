# Anótalo

App web donde cualquier persona registra, por voz o por texto, lo que necesita recordar: a quién le debe, quién le debe a usted, y pendientes con fecha. Sin crear cuenta: cada persona tiene su propio cuaderno, identificado por su navegador.

Construido para el [Hackathon AWS de Código Facilito](https://codigofacilito.com/aws/hackathon).

## El problema

Mucha gente anota sus cuentas y pendientes a mano, en un cuaderno o de memoria. Anótalo reemplaza ese cuaderno: se habla o se escribe en lenguaje natural ("le presté 50 mil a Juan, me paga el viernes") y la app entiende, guarda y después responde preguntas ("¿cuánto me debe Juan?").

## Cómo funciona

1. La persona abre la web, graba un audio o escribe una nota.
2. La API valida los límites y consume el contador diario antes de gastar Transcribe o Bedrock. Si es texto sigue directo; si es audio, la Lambda lo sube a S3 y arranca un trabajo de Transcribe, y el frontend consulta el estado hasta tener el texto.
3. Un modelo de lenguaje extrae: tipo de nota (me deben / debo / recordatorio), persona, detalle, valor y fecha, y la nota queda guardada como borrador.
4. La persona confirma o descarta el borrador (PATCH): confirmarla la pasa a `activo`; los borradores sin confirmar expiran solos a las 24 horas por TTL.
5. Al abrir la app, muestra lo que vence hoy y responde preguntas sobre los pendientes guardados.

## Arquitectura y servicios de AWS

![Arquitectura de Anótalo](docs/arquitectura.png)

Navegador → **API Gateway** → **Lambda** → **S3** / **Transcribe** / **Bedrock** → **DynamoDB**

| # | Servicio | Para qué |
|---|---|---|
| 1 | **Amazon DynamoDB** | Notas de cada persona y contadores de límites diarios |
| 2 | **IAM** | Rol de ejecución de la Lambda con permisos acotados |
| 3 | **AWS Lambda** | Backend: texto, audio, Bedrock, DynamoDB |
| 4 | **Amazon S3** | Audio temporal mientras Transcribe lo procesa (TTL 1 día) |
| 5 | **Amazon Transcribe** | Convierte nota de voz en texto |
| 6 | **Amazon Bedrock** | Extrae tipo, persona, valor y fecha del texto (Nova Micro primario, Claude Haiku fallback) |
| 7 | **Amazon API Gateway (HTTP API)** | Expone la Lambda por HTTPS con CORS |
| 8 | **AWS Amplify Hosting** | Publica la web estática |
| 9 | **Amazon CloudWatch** | Logs, métricas y alarmas |

## Estructura del repositorio

```
.
├── docs/
│   ├── arquitectura.png                     # diagrama AWS
│   ├── arquitectura.md                      # decisiones de diseño y contrato API
│   └── Panel moderno de notas Anótalo.png   # prototipo del frontend
├── infra/                   # Terraform
│   ├── main.tf              # proveedor AWS + etiquetas
│   ├── dynamodb.tf          # tablas notas y contadores, GSI
│   ├── iam.tf               # rol Lambda (Bedrock con resources: *)
│   ├── lambda.tf            # función Python 3.13 + variables de entorno
│   ├── apigateway.tf        # HTTP API con CORS + ruta OPTIONS explícita
│   ├── s3.tf                # bucket de audio + ciclo de vida 1 día
│   ├── cloudwatch.tf        # log groups (7 días) + alarmas
│   ├── variables.tf         # aws_region, topes diarios
│   ├── outputs.tf           # api_url, bucket, tablas
│   └── terraform.tfvars.example
├── backend/
│   ├── handler.py           # lambda_handler — paginación, CORS, Bedrock
│   └── requirements.txt
├── tests/
│   ├── seed_pruebas.py      # inserta notas de prueba en DynamoDB
│   ├── pruebas_locales.py   # smoke tests del handler sin desplegar
│   └── README.md
└── frontend/
    ├── public/
    │   └── favicon.svg      # ícono de la app
    ├── package.json         # astro ^5, tailwindcss ^4
    ├── astro.config.mjs     # output: 'static'
    ├── src/
    │   ├── pages/
    │   │   └── index.astro  # página principal + lógica JS
    │   ├── components/      # Sidebar, NuevaNota, VenceHoy, ListaNotas,
    │   │                    # VistaMisNotas, Preguntar, ModalCuaderno
    │   └── styles/
    │       └── global.css   # Tailwind v4 + modo oscuro con @variant dark
    └── .env.example         # VITE_API_URL
```

## Frontend

Construido en **Astro 5** con **Tailwind CSS v4** (salida estática).

### Páginas

| Sección | Descripción |
|---|---|
| **Inicio** | Nueva nota (texto/voz), pendientes de hoy, lista resumida |
| **Mis notas** | Lista completa con filtros, ordenamiento y paginación |
| **Preguntar** | Consulta en lenguaje natural a la IA sobre tus notas |

### Funcionalidades

- **Filtros:** Todas / Me deben / Debo / Recordatorios
- **Ordenamiento:** Más recientes / Más antiguos / Mayor valor / Menor valor / Próximos a vencer
- **Paginación:** 20 notas por página con "Cargar más", acumula en caché local
- **Modo oscuro:** toggle ☀️/🌙 con persistencia en `localStorage` y detección automática de `prefers-color-scheme`
- **Favicon SVG** personalizado
- **Mensajes de error amigables** por código de respuesta del backend
- **Notas de ejemplo** cuando el backend no está disponible

## Backend (Lambda)

### Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/notas` | Crea nota desde texto (Bedrock extrae campos) |
| `POST` | `/notas/audio` | Sube audio a S3 y arranca transcripción |
| `GET` | `/notas?cursor=<id>` | Lista notas paginadas (20 por página) |
| `GET` | `/vence-hoy` | Notas activas que vencen hoy |
| `GET` | `/transcripcion/{job_id}` | Estado del trabajo de transcripción |
| `POST` | `/preguntas` | Consulta a Bedrock sobre notas activas |
| `PATCH` | `/notas/{nota_id}` | Acciones: `confirmar`, `resolver`, `eliminar` |
| `OPTIONS` | `/{proxy+}` | Preflight CORS (antes de validar cuaderno) |

### Paginación

```json
{
  "notas": [...],
  "siguiente_cursor": "1734567890#uuid-...",
  "total_pagina": 20
}
```

Cuando `siguiente_cursor` es `null` no hay más páginas.

### Modelos de Bedrock

- **Primario:** `us.amazon.nova-micro-v1:0` ($0.035/1M tokens)
- **Fallback:** `anthropic.claude-3-haiku-20240307-v1:0` (si Nova falla por throttling)

## Modelo de datos (DynamoDB)

Tabla `notas`:

| Campo | Tipo | Para qué |
|---|---|---|
| `usuario_id` (PK) | String | UUID del navegador — cada cuaderno ve solo sus notas |
| `nota_id` (SK) | String | `timestamp#uuid` para orden descendente |
| `tipo` | String | `me_deben` / `debo` / `recordatorio` |
| `persona` | String? | Nombre asociado |
| `detalle` | String | Texto procesado |
| `valor` | Number? | Monto |
| `fecha_vencimiento` | String? | `YYYY-MM-DD` |
| `estado` | String | `borrador` / `activo` / `resuelto` / `eliminado` |
| `expira_en` | Number? | TTL solo en borradores (creación + 24h) |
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
| Texto por nota | 500 caracteres | Validación en Lambda |
| Audio por nota | 60 seg / 4 MB | Validación en Lambda |
| Requests/seg en API Gateway | 10 (ráfaga 20) | Throttling en stage `prod` |

## Cómo levantar el proyecto

**Requisitos:** Node.js 20+, Python 3.12+, Terraform 1.9+.

**Frontend:**

```bash
cd frontend
npm install
cp .env.example .env   # poner VITE_API_URL con la salida de terraform output api_url
npm run dev            # http://localhost:4321
npm run build          # compila a frontend/dist
```

**Backend (venv local):**

```bash
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1   # Windows
source .venv/bin/activate    # macOS/Linux
pip install -r requirements.txt
```

**Notas de prueba en DynamoDB:**

```bash
cd tests
# UUID en: F12 → Application → Local Storage → anotalo_cuaderno
python seed_pruebas.py <tu-uuid>
```

**Smoke tests del handler:**

```bash
cd tests
python pruebas_locales.py
```

**Infraestructura:**

```bash
cd infra
cp terraform.tfvars.example terraform.tfvars   # aws_region=us-east-2
terraform init && terraform plan && terraform apply
terraform output api_url
```

## Identidad sin cuenta

El frontend genera un UUID con `crypto.randomUUID()` al primer acceso, lo guarda en `localStorage` como `anotalo_cuaderno` y lo envía en la cabecera `x-cuaderno-id`. La Lambda lo usa como clave de partición — cada cuaderno ve solo sus notas.

La app expone este UUID como "código de tu cuaderno" para recuperar las notas en otro navegador.

## Pasos de construcción

- [x] **1. Arquitectura** — `docs/arquitectura.png` y `docs/arquitectura.md`
- [x] **2. Terraform** — DynamoDB, IAM, S3, Lambda, API Gateway, CloudWatch
- [x] **3. Lambda** — texto, audio, Bedrock, paginación, CORS
- [x] **4. Frontend** — Astro 5 + Tailwind v4, prototipo fiel, modo oscuro, filtros, paginación, favicon
- [ ] **5. Despliegue en Amplify Hosting**
- [ ] **6. Pruebas de punta a punta**
- [ ] **7. Video de demo**

## Próximos pasos

- Notificaciones push (Web Push) para pendientes que vencen hoy
- App móvil nativa
- Edición de notas desde la interfaz
