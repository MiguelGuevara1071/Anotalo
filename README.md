# Anótalo

App web donde cualquier persona registra, por voz o por texto, lo que necesita recordar: a quién le debe, quién le debe a usted, y pendientes con fecha. Sin crear cuenta: cada persona tiene su propio cuaderno, identificado por su navegador.

Construido para el [Hackathon AWS de Código Facilito](https://codigofacilito.com/aws/hackathon).

## El problema

Mucha gente anota sus cuentas y pendientes a mano, en un cuaderno o de memoria. Anótalo reemplaza ese cuaderno: se habla o se escribe en lenguaje natural ("le presté 50 mil a Juan, me paga el viernes") y la app entiende, guarda y después responde preguntas ("¿cuánto me debe Juan?").

## Cómo funciona

1. La persona abre la web, graba un audio o escribe una nota.
2. La API valida los límites y consume el contador diario antes de gastar Transcribe o Bedrock. Si es texto, sigue directo; si es audio, la Lambda lo sube a S3 y arranca un trabajo de Transcribe, y el frontend consulta el estado hasta tener el texto (la Lambda nunca se queda esperando el trabajo).
3. Un modelo de lenguaje extrae: tipo de nota (me deben / debo / recordatorio), persona, detalle, valor y fecha, y la nota queda guardada en DynamoDB como borrador.
4. La persona confirma o descarta el borrador (PATCH): confirmarla la pasa a `activo` y descartarla la elimina; los borradores sin confirmar expiran solos a las 24 horas por TTL.
5. Al abrir la app, muestra lo que vence hoy y responde preguntas sobre los pendientes guardados.

## Arquitectura y servicios de AWS

![Arquitectura de Anótalo](docs/arquitectura.png)

Navegador (web responsiva) → **API Gateway** → **Lambda** → **S3** / **Transcribe** / **Bedrock** → **DynamoDB**

| Orden | Servicio | Para qué |
|---|---|---|
| 1 | **Amazon DynamoDB** | Guarda las notas de cada persona y los contadores de límites diarios |
| 2 | **IAM (roles y políticas)** | Rol de ejecución de la Lambda, con permisos acotados solo a los recursos que necesita |
| 3 | **AWS Lambda** | Backend: recibe texto o audio, llama a Transcribe y Bedrock, guarda y consulta en DynamoDB |
| 4 | **Amazon S3** | Guarda el audio temporalmente mientras Transcribe lo procesa; regla de ciclo de vida borra objetos a 1 día |
| 5 | **Amazon Transcribe** | Convierte la nota de voz en texto |
| 6 | **Amazon Bedrock (Nova Micro)** | Extrae tipo, persona, valor y fecha del texto |
| 7 | **Amazon API Gateway (HTTP API)** | Expone la Lambda por HTTPS con CORS habilitado |
| 8 | **AWS Amplify Hosting** | Publica la web responsiva |
| 9 | **Amazon CloudWatch** | Logs, métricas y alarmas de Lambda y API Gateway |

## Frontend

La interfaz está construida en **Astro 5** con **Tailwind CSS v4** (salida estática). Diseño fiel al prototipo original, con soporte completo de modo oscuro.

### Páginas y componentes

| Componente | Descripción |
|---|---|
| `Sidebar.astro` | Navegación lateral con logo, links y tarjeta "Sin cuenta" |
| `NuevaNota.astro` | Formulario de texto y botón de grabación de voz |
| `VenceHoy.astro` | Panel de pendientes que vencen hoy con ícono calendario+reloj |
| `ListaNotas.astro` | Lista resumida en la vista de Inicio |
| `VistaMisNotas.astro` | Vista completa con filtros, ordenamiento y paginación |
| `Preguntar.astro` | Interfaz de consulta de IA centrada en pantalla |
| `ModalCuaderno.astro` | Modal para copiar/pegar el código del cuaderno |

### Funcionalidades del frontend

- **Filtros en "Mis notas":** Todas / Me deben / Debo / Recordatorios — filtrando en cliente sobre las notas cargadas
- **Ordenamiento:** Más recientes / Más antiguos / Mayor valor / Menor valor / Próximos a vencer
- **Paginación:** 20 notas por página con botón "Cargar más" que acumula en caché local
- **Modo oscuro:** toggle ☀️/🌙 con persistencia en `localStorage` y detección automática de preferencia del sistema
- **Contador de resultados:** muestra cuántas notas hay por filtro activo
- **Estado vacío:** mensaje descriptivo cuando un filtro no tiene resultados
- **Mensajes de error amigables:** traduce los códigos de error del backend a mensajes legibles
- **Notas de ejemplo:** muestra datos demo cuando el backend no está disponible

### Modo oscuro

El modo oscuro se activa con la clase `.dark` en `<html>` y se gestiona completamente con CSS vía `@variant dark` de Tailwind v4. La preferencia se guarda en `localStorage` bajo la clave `anotalo_dark`. Si no hay preferencia guardada, se detecta automáticamente con `prefers-color-scheme`.

## Backend (Lambda)

### Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/notas` | Crea una nota desde texto (pasa por Bedrock para extraer campos) |
| `POST` | `/notas/audio` | Sube audio a S3 y arranca transcripción |
| `GET` | `/notas?cursor=<id>` | Lista notas paginadas (20 por página) con cursor opcional |
| `GET` | `/vence-hoy` | Notas activas con `fecha_vencimiento` = fecha local del cliente |
| `GET` | `/transcripcion/{job_id}` | Estado del trabajo de transcripción |
| `POST` | `/preguntas` | Consulta a Bedrock sobre las notas activas del cuaderno |
| `PATCH` | `/notas/{nota_id}` | Acciones sobre una nota: `confirmar`, `resolver`, `eliminar` |
| `OPTIONS` | `/{proxy+}` | Preflight CORS — responde antes de validar cuaderno |

### Paginación

`GET /notas` acepta el parámetro `?cursor=<nota_id>` para paginar. Devuelve:

```json
{
  "notas": [...],
  "siguiente_cursor": "1734567890#uuid-...",
  "total_pagina": 20
}
```

Cuando `siguiente_cursor` es `null` no hay más páginas. El frontend acumula las páginas en `window._misNotasCache` y los filtros/ordenamiento actúan sobre todos los datos cargados.

### CORS

Todos los responses incluyen los headers:
```
Access-Control-Allow-Origin: *
Access-Control-Allow-Methods: GET, POST, PATCH, OPTIONS
Access-Control-Allow-Headers: content-type, x-cuaderno-id, x-fecha-local
```

Las peticiones `OPTIONS` (preflight) se responden antes de validar el `x-cuaderno-id`, evitando el bloqueo del navegador.

### Modelos de Bedrock

- **Primario:** `us.amazon.nova-micro-v1:0` (el más económico, $0.035/1M tokens de entrada)
- **Fallback:** `anthropic.claude-3-haiku-20240307-v1:0` (si Nova falla por `ThrottlingException`)

## Modelo de datos (DynamoDB)

Tabla `notas`:

| Campo | Tipo | Para qué |
|---|---|---|
| `usuario_id` (PK) | String | Identificador anónimo del navegador |
| `nota_id` (SK) | String | `timestamp#uuid`, para listar en orden descendente |
| `tipo` | String | `me_deben` / `debo` / `recordatorio` |
| `persona` | String (opcional) | Nombre asociado |
| `detalle` | String | Texto de la nota procesado |
| `valor` | Number (opcional) | Monto |
| `fecha_vencimiento` | String `YYYY-MM-DD` (opcional) | Cuándo vence |
| `estado` | String | `borrador` / `activo` / `resuelto` / `eliminado` |
| `expira_en` | Number (solo borradores) | TTL: creación + 24h |
| `creado_en` | String ISO | Timestamp de creación |
| `origen` | String | `texto` / `audio` / `seed` |

**GSI:** partición `fecha_vencimiento`, ordenamiento `usuario_id`. Lo usa `GET /vence-hoy`.

Tabla `contadores`: límites diarios por cuaderno (`usuario#<id>#<fecha>`), global (`global#<fecha>`) y preguntas (`preguntas#<id>#<fecha>`).

## Infraestructura (Terraform)

```
infra/
├── main.tf          # proveedor AWS + etiquetas comunes
├── dynamodb.tf      # tablas notas y contadores, GSI
├── iam.tf           # rol Lambda con permisos acotados (Bedrock con resources: *)
├── lambda.tf        # función Python 3.13 + variables de entorno
├── apigateway.tf    # HTTP API con CORS, ruta catch-all + ruta OPTIONS explícita
├── s3.tf            # bucket de audio + ciclo de vida 1 día
├── cloudwatch.tf    # log groups (retención 7 días) + alarmas
├── variables.tf     # aws_region, topes diarios
└── outputs.tf       # api_url, bucket, tablas
```

Cambios recientes en infra:
- Ruta `OPTIONS /{proxy+}` explícita en API Gateway para que el preflight CORS no falle
- IAM Bedrock con `resources = ["*"]` para evitar `AccessDeniedException` con inference profiles
- Variable `MODELO_FALLBACK` apunta a `anthropic.claude-3-haiku-20240307-v1:0`

## Estructura del repositorio

```
.
├── docs/
│   ├── arquitectura.png                    # diagrama AWS
│   ├── arquitectura.md                     # decisiones de diseño y contrato API
│   └── Panel moderno de notas Anótalo.png  # prototipo de diseño del frontend
├── infra/                    # Terraform
├── backend/
│   ├── handler.py            # lambda_handler con paginación y CORS
│   └── requirements.txt
├── tests/
│   ├── seed_pruebas.py       # inserta notas de prueba en DynamoDB
│   └── pruebas_locales.py    # valida el handler sin desplegar (smoke tests)
└── frontend/
    ├── package.json          # astro ^5, tailwindcss ^4
    ├── astro.config.mjs      # output: 'static', plugin tailwindcss vite
    ├── src/
    │   ├── pages/
    │   │   └── index.astro   # página principal + toda la lógica JS
    │   ├── components/       # Sidebar, NuevaNota, VenceHoy, ListaNotas,
    │   │                     # Preguntar, VistaMisNotas, ModalCuaderno
    │   └── styles/
    │       └── global.css    # Tailwind v4 + modo oscuro con @variant dark
    └── .env.example          # VITE_API_URL
```

## Cómo levantar el proyecto

**Requisitos:** Node.js 20+, Python 3.12+, Terraform 1.9+.

**Frontend en local:**

```bash
cd frontend
npm install
cp .env.example .env
# Editar .env: VITE_API_URL=<salida de terraform output api_url>
npm run dev        # http://localhost:4321
npm run build      # compila a frontend/dist
```

**Insertar notas de prueba en DynamoDB:**

```bash
cd tests
# Activar el venv del backend primero
..\backend\.venv\Scripts\Activate.ps1   # Windows
source ../backend/.venv/bin/activate    # macOS/Linux

# El UUID se encuentra en: F12 → Application → Local Storage → anotalo_cuaderno
python seed_pruebas.py <tu-uuid-del-navegador>
```

**Smoke tests del handler (sin desplegar):**

```bash
cd tests
python pruebas_locales.py
```

**Infraestructura:**

```bash
cd infra
cp terraform.tfvars.example terraform.tfvars   # fijar aws_region=us-east-2
terraform init
terraform plan
terraform apply
terraform output api_url
```

## Identidad sin cuenta

El frontend genera un UUID con `crypto.randomUUID()` al primer acceso y lo guarda en `localStorage` como `anotalo_cuaderno`. Viaja en la cabecera `x-cuaderno-id` de cada petición. La Lambda lo usa como clave de partición en DynamoDB — cada cuaderno ve solo sus notas.

La app muestra este UUID como "código de tu cuaderno" para que el usuario pueda recuperar sus notas en otro navegador copiando y pegando el código.

## Límites y protección contra abuso

| Límite | Valor | Mecanismo |
|---|---|---|
| Notas por cuaderno/día | 20 | Escritura condicional DynamoDB |
| Preguntas por cuaderno/día | 30 | Escritura condicional DynamoDB |
| Notas globales/día | 200 | Escritura condicional DynamoDB |
| Texto por nota | 500 caracteres | Validación en Lambda |
| Audio por nota | 60 seg / 4 MB | Validación en Lambda |
| Requests/seg en API Gateway | 10 (ráfaga 20) | Throttling en stage `prod` |

## Pasos de construcción

- [x] **1. Arquitectura** — `docs/arquitectura.png` y `docs/arquitectura.md`
- [x] **2. Terraform** — DynamoDB, IAM, S3, Lambda, API Gateway, CloudWatch
- [x] **3. Lógica de la Lambda** — texto, audio, Bedrock, paginación, CORS
- [x] **4. Frontend** — Astro 5 + Tailwind v4, diseño fiel al prototipo, modo oscuro, filtros, paginación
- [ ] **5. Despliegue en Amplify Hosting**
- [ ] **6. Pruebas de punta a punta**
- [ ] **7. Video de demo**

## Próximos pasos

- Notificaciones push (Web Push) para pendientes que vencen hoy
- App móvil nativa
- Edición de notas desde la interfaz


App web donde cualquier persona registra, por voz o por texto, lo que necesita recordar: a quién le debe, quién le debe a usted, y pendientes con fecha. Sin crear cuenta: cada persona tiene su propio cuaderno, identificado por su navegador.

Construido para el [Hackathon AWS de Código Facilito](https://codigofacilito.com/aws/hackathon).

## El problema

Mucha gente anota sus cuentas y pendientes a mano, en un cuaderno o de memoria. Anótalo reemplaza ese cuaderno: se habla o se escribe en lenguaje natural ("le presté 50 mil a Juan, me paga el viernes") y la app entiende, guarda y después responde preguntas ("¿cuánto me debe Juan?").

## Cómo funciona

1. La persona abre la web, graba un audio o escribe una nota.
2. La API valida los límites y consume el contador diario antes de gastar Transcribe o Bedrock. Si es texto, sigue directo; si es audio, la Lambda lo sube a S3 y arranca un trabajo de Transcribe, y el frontend consulta el estado hasta tener el texto (la Lambda nunca se queda esperando el trabajo).
3. Un modelo de lenguaje extrae: tipo de nota (me deben / debo / recordatorio), persona, detalle, valor y fecha, y la nota queda guardada en DynamoDB como borrador.
4. La persona confirma o descarta el borrador (PATCH): confirmarla la pasa a `activo` y descartarla la elimina; los borradores sin confirmar expiran solos a las 24 horas por TTL.
5. Al abrir la app, muestra lo que vence hoy y responde preguntas sobre los pendientes guardados.

## Arquitectura y servicios de AWS

![Arquitectura de Anótalo](docs/arquitectura.png)

> `docs/arquitectura.png` (el diagrama, con íconos de AWS) y `docs/arquitectura.md` (las decisiones de diseño y el contrato de la API) los genera el agente como primer paso de construcción, antes de escribir infraestructura. Ver abajo.

Navegador (web responsiva) → **API Gateway** → **Lambda** → **S3** / **Transcribe** / **Bedrock** → **DynamoDB**

| Orden | Servicio | Para qué |
|---|---|---|
| 1 | **Amazon DynamoDB** | Guarda las notas de cada persona y los contadores de límites diarios (tabla base, todo lo demás depende de ella) |
| 2 | **IAM (roles y políticas)** | Rol de ejecución de la Lambda, con permisos acotados solo a los recursos que necesita |
| 3 | **AWS Lambda** | Backend: recibe texto o audio, llama a Transcribe y Bedrock, guarda y consulta en DynamoDB |
| 4 | **Amazon S3** | Guarda el audio de forma temporal mientras Transcribe lo procesa; una regla de ciclo de vida borra los objetos a 1 día (Transcribe por lotes exige que el medio esté en S3) |
| 5 | **Amazon Transcribe** | Convierte la nota de voz en texto: la Lambda arranca el trabajo (`start_transcription_job`) contra el objeto en S3 y el frontend consulta el estado hasta que está listo |
| 6 | **Amazon Bedrock (Nova Micro)** | Extrae tipo, persona, valor y fecha del texto (invocado desde el código de la Lambda) |
| 7 | **Amazon API Gateway (HTTP API)** | Expone la Lambda por HTTPS a la web, con CORS habilitado |
| 8 | **AWS Amplify Hosting** | Publica la web responsiva y da el enlace para compartir con el jurado |
| 9 | **Amazon CloudWatch** | Logs, métricas y alarmas de Lambda y API Gateway |

No se usan EC2, RDS ni OpenSearch, para mantener el costo casi en cero dentro del plan Free.

## Modelo de datos (DynamoDB)

> El código de infraestructura (`infra/dynamodb.tf`) lo genera el agente a partir de esta estructura, como parte del paso 2 de construcción. Los nombres reales en la cuenta llevan el prefijo de la app: las tablas se crean como `anotalo-notas` y `anotalo-contadores` (la Lambda las recibe por la variable de entorno `TABLA_NOTAS` / `TABLA_CONTADORES`, sin nombre hardcodeado), y el bucket de audio como `anotalo-audio-<id-de-cuenta>`.

Tabla `notas`:

| Campo | Tipo | Para qué |
|---|---|---|
| `usuario_id` (clave de partición) | String | Identificador anónimo del navegador — cada quien ve solo lo suyo |
| `nota_id` (clave de ordenamiento) | String | Único por nota, ej. `timestamp#uuid`, para listarlas en orden (la consulta pide `ScanIndexForward = false` para mostrar las más recientes primero) |
| `tipo` | String | `me_deben` / `debo` / `recordatorio` |
| `persona` | String (opcional) | Nombre asociado; vacío si es un recordatorio sin persona |
| `detalle` | String | El texto de la nota, ya procesado |
| `valor` | Number (opcional) | Monto; vacío si no aplica |
| `fecha_vencimiento` | String `YYYY-MM-DD` (opcional) | Cuándo cobrar, pagar o recordar. Si no aplica, el campo **se omite** (no se guarda vacío): DynamoDB no acepta cadena vacía como clave y, sin el atributo, el ítem simplemente no aparece en el GSI, que es justo lo que se quiere |
| `estado` | String | `borrador` / `activo` / `resuelto` / `eliminado` (borrado lógico). `borrador` es la nota ya interpretada por Bedrock a la espera de confirmación de la persona |
| `expira_en` | Number (solo borradores) | Epoch en segundos: creación + 24 h, para el TTL de DynamoDB. Terraform habilita el TTL de la tabla con este atributo; los ítems sin él (notas confirmadas) no expiran. El purgado es asincrónico, así que la lógica se rige por `estado`, no por la presencia del ítem |
| `creado_en` | String ISO | Cuándo se creó la nota |
| `origen` | String | `texto` / `audio` |

Solo `usuario_id`, `nota_id` y `fecha_vencimiento` participan como clave; el resto de campos no se declara en Terraform (DynamoDB no tiene esquema fijo), con una única excepción: el TTL de la tabla se habilita en Terraform con el atributo `expira_en`.

**Índice secundario global (GSI):** partición `fecha_vencimiento`, ordenamiento `usuario_id`. Lo usa hoy `GET /vence-hoy` (notas activas que vencen en el día, por cuaderno), y deja lista además la consulta "qué vence hoy, en toda la base" que necesitarán las notificaciones (ver Próximos pasos) sin tener que migrar datos después.

**Tabla `contadores` (límites diarios):** partición `contador_id` con tres formas de ítem: `usuario#<usuario_id>#<YYYY-MM-DD>` (límite de 20 notas por persona al día), `global#<YYYY-MM-DD>` (tope total de notas al día en toda la app) y `preguntas#<usuario_id>#<YYYY-MM-DD>` (límite de 30 preguntas al día por cuaderno).

**Orden unificado de cada solicitud (texto, audio y preguntas por igual):** 1) validar el payload — cabecera del cuaderno, longitud del texto, tamaño, duración y formato del audio —; 2) consumir el contador con un `UpdateItem` `ADD valor :uno` condicionado a `attribute_not_exists(valor) OR valor < :tope` — la condición crea el ítem del día cuando todavía no existe y nunca deja pasar el tope —, sobre el ítem que aplique (usuario y global para notas; preguntas para consultas); 3) solo entonces consumir servicios con costo: Bedrock (texto y preguntas) o S3 + Transcribe (audio). Con escrituras condicionales el contador es atómico, sin funciones extra y con costo mínimo. El consumo se registra en la solicitud que dispara el costo — la extracción inmediata en texto, el arranque de Transcribe en audio, la consulta en preguntas —, no al confirmar el borrador, y un fallo posterior de Bedrock o Transcribe no devuelve el consumo: ese intento cuenta, lo que también refuerza el control de abuso.

Los «días» de los contadores y la comparación de «vence hoy» los determina la **fecha local del navegador de la persona**, enviada en la cabecera `x-fecha-local: YYYY-MM-DD` de cada petición. La Lambda la lee directamente, sin calcular zonas horarias del servidor: funciona igual para Colombia, México, España o cualquier otro país. Si la cabecera no llega (petición directa a la API sin el frontend), la Lambda cae al cálculo con la variable de entorno `TZ_APP` (`America/Bogota` por defecto) como respaldo. Los topes (20 notas y 30 preguntas por cuaderno, y el tope global) llegan como variables de Terraform.

**Ítems internos de la tabla `notas`:** además de las notas, la tabla guarda `job#<job_id>` como `nota_id` de un ítem de asociación de trabajos de Transcribe: lleva el `usuario_id` del cuaderno que subió el audio y, cuando el trabajo completa, la `nota_id` del borrador creado, con `expira_en` a 24 h. Es lo que respalda el `404` del polling de otro cuaderno y la idempotencia de `GET /transcripcion/{job_id}`. Esa idempotencia es atómica: al completarse el trabajo, la Lambda fija la `nota_id` en el ítem `job#<job_id>` con una actualización condicionada (`attribute_not_exists(nota_id)`); solo la invocación que gana esa condición ejecuta Bedrock y crea el borrador, y las consultas repetidas o concurrentes pierden la condición, no gastan Bedrock y devuelven el borrador ya existente.

Modo de facturación recomendado: `PAY_PER_REQUEST` (bajo demanda), para no tener que calcular capacidad con un tráfico tan impredecible como el de un hackathon. El cupo siempre gratis de DynamoDB (25 RCU/WCU) solo aplica al modo con capacidad provisionada, no a este; en modo bajo demanda se cobra desde la primera solicitud, pero con el volumen de un hackathon el costo real es de fracciones de centavo, cubierto por los mismos créditos de la cuenta que ya cubren Transcribe y Bedrock.

## Pasos de construcción

- [x] **1. Arquitectura en `docs/`** — `docs/arquitectura.png` (diagrama con íconos de AWS) y `docs/arquitectura.md` (decisiones de diseño y contrato de la API: rutas, entradas y salidas).
- [x] **2. Terraform (`infra/`)** — DynamoDB (`notas` con su GSI, `contadores`), rol de IAM, bucket S3 temporal con ciclo de vida de borrado a 1 día, Lambda (esqueleto), API Gateway con CORS. Se despliega vacío o con una Lambda mínima primero, para validar que todo conecta. El `provider` de Terraform lleva fija la región asignada del proyecto.
- [ ] **3. Lógica de la Lambda (`backend/`)** — transcripción de audio, prompt a Bedrock, guardado y consulta en DynamoDB. Se prueba primero con texto, luego con audio.
- [ ] **4. Frontend (`frontend/`)** — web responsiva con campo de texto, botón de micrófono y pantalla de pendientes. Se conecta al API Gateway ya desplegado.
- [ ] **5. Despliegue del frontend** — Amplify Hosting conectado al repositorio.
- [ ] **6. Pruebas de punta a punta** — texto y audio, en computador y en celular.
- [ ] **7. README, costos y video de demo** — documentar lo construido y grabar la demostración.

### Paso a paso del despliegue de la infraestructura (paso 2)

1. `aws login` — sesión de AWS para la máquina local (credenciales temporales que rotan solas).
2. `cd infra && terraform init` — descarga proveedores y crea el lockfile (ya validado con `terraform validate`).
3. `terraform plan` — revisar que solo crea recursos (dos tablas DynamoDB, rol y política IAM, bucket S3, Lambda, HTTP API, dos log groups, tres alarmas): cero reemplazos ni destrucciones.
4. `terraform apply` — crea todo en la región asignada (`us-east-2`); tarda uno o dos minutos.
5. `terraform output api_url` — esa URL es el `VITE_API_URL` del frontend (paso 4).
6. Prueba de humo sin frontend (este paso no lo necesita): pedir `GET <api_url>/notas` desde el navegador, PowerShell (`Invoke-RestMethod`) o `curl` y ver el JSON del esqueleto (`{"mensaje": "esqueleto desplegado"}`) valida la cadena cliente HTTP → API Gateway → Lambda sin lógica de negocio. (La raíz sola no empareja: la ruta es catch-all con segmento.) El frontend del paso 4 será después solo un consumidor más de esa URL.
7. `terraform destroy` cuando la app no se use tras la demo, para no acumular consumo. Borra todo lo creado (con datos incluidos: notas y audios desaparecen), salvo el frontend de Amplify Hosting del paso 5, que se borra desde su propia consola.

Costo fijo de este despliegue: las tres alarmas de CloudWatch (~0,30 USD al mes en total) más centavos de almacenamiento de logs y de S3; el resto (Lambda, DynamoDB, API Gateway, S3) solo cobra por uso y a escala cero no factura. Bedrock y Transcribe se invocan recién desde el paso 3, ya frenados por los contadores diarios.

## Estructura del repositorio

```
.
├── .gitignore                # ignora node_modules, .venv, tfstate, zips de Lambda, .env
├── docs/
│   ├── arquitectura.png      # diagrama con íconos de AWS
│   └── arquitectura.md       # decisiones de diseño y contrato de la API
├── infra/                    # Terraform
│   ├── main.tf               # proveedor AWS + etiquetas comunes
│   ├── dynamodb.tf           # tablas notas y contadores, GSI
│   ├── iam.tf                # rol de ejecución de la Lambda, permisos acotados
│   ├── lambda.tf             # función Python + empaquetado con archive_file
│   ├── apigateway.tf         # HTTP API con CORS y throttling
│   ├── s3.tf                 # bucket temporal de audio + ciclo de vida de 1 día
│   ├── cloudwatch.tf         # log groups con retención y alarmas
│   ├── variables.tf           # aws_region (obligatoria, sin default) y topes diarios (notas y preguntas por cuaderno, tope global)
│   ├── outputs.tf            # api_url para el frontend y nombres de bucket y tablas
│   └── terraform.tfvars.example
├── backend/                  # código de la Lambda
│   ├── handler.py            # lambda_handler, nivel de log por LOG_LEVEL
│   └── requirements.txt      # boto3 empaquetado en el zip
└── frontend/                 # web responsiva en Astro (salida estática)
    ├── package.json          # astro ^5, scripts dev/build/preview
    ├── astro.config.mjs       # output: 'static'
    ├── tsconfig.json
    ├── .env.example          # VITE_API_URL (copiar a .env, ignorado por git)
    └── src/pages/index.astro # pantalla inicial
```

## Cómo levantar, compilar y desplegar

Antes de aplicar por primera vez: confirmar la región asignada del proyecto en AWS Settings (View all projects > Overview > Additional Info > Region) y verificar que Lambda, API Gateway, DynamoDB, S3, Transcribe, Bedrock con Nova Micro y Amplify Hosting estén disponibles en esa región y habilitados en el plan de la cuenta. Todos los recursos se crean únicamente en esa región.

Requisitos locales: Node.js 20 LTS o superior, Python 3.12+ (la misma versión mayor que el runtime de la Lambda) y Terraform 1.9+.

**Backend (Python de la Lambda) en local:**

```bash
cd backend
python -m venv .venv
# Windows (PowerShell):  .venv\Scripts\Activate.ps1
# macOS / Linux:         source .venv/bin/activate
pip install -r requirements.txt

# humo del handler sin desplegar: invoca el handler con un evento vacío
python -c "from handler import lambda_handler; print(lambda_handler({}, None))"
```

**Frontend (Astro) en local:**

```bash
cd frontend
npm install
cp .env.example .env      # Windows: Copy-Item .env.example .env
# editar .env y poner en VITE_API_URL la salida de `terraform output api_url`
npm run dev               # servidor de desarrollo en http://localhost:4321
npm run build             # compila a frontend/dist (lo que publica Amplify)
npm run preview           # sirve el build compilado en local
```

**Infraestructura (Terraform):**

El proveedor toma las credenciales del perfil `default` (sesión de `aws login`) a través de un `credential_process` en `~/.aws/config`: el puente convierte la sesión del CLI en las credenciales JSON que Terraform espera (`C:\Users\USER\Tools\terraform\cred.bat`).

```bash
cd infra
cp terraform.tfvars.example terraform.tfvars   # fijar aws_region con la región asignada
terraform init
terraform plan
terraform apply
terraform output api_url       # esta URL va al VITE_API_URL del frontend
```

El frontend se publica por separado en **Amplify Hosting**, conectado al repositorio desde la consola de AWS: al crear la app, directorio base `frontend`, comando de build `npm run build` y directorio de salida `dist`. Cada `git push` a la rama conectada vuelve a desplegar. Para desmontar todo lo creado: `terraform destroy` desde `infra/` (Terraform solo borra lo que está en su estado, así que no se borra la carpeta ni el `terraform.tfstate` a mano antes del destroy). El destroy es destructivo e irreversible: elimina las dos tablas de DynamoDB **con sus datos** y el bucket de audio con su contenido (`force_destroy`). El frontend publicado en Amplify Hosting (paso 5) queda fuera de Terraform y se desconecta y borra desde su consola. Sin estado previo: la cuenta queda como antes del paso 2.

## Identidad sin cuenta y protección contra abuso

**Decisión de diseño:** la app no pide registro ni login. El objetivo es que el jurado abra el enlace y la pruebe sin fricción; el control de costo y abuso se hace con límites, no con autenticación.

- El frontend genera el identificador del cuaderno con `crypto.randomUUID()` (imposible de adivinar) y lo guarda en `localStorage`; la Lambda lo usa tal cual como clave de partición. El identificador nunca viaja en URLs ni se registra en logs.
- **Aislamiento en la práctica, no garantía del servidor:** sin cuenta, ninguna API puede verificar quién es el dueño de un identificador. Cualquiera que conozca el UUID de otro cuaderno podría consultarlo. La app se apoya en que el UUID es secreto y no se comparte, y eso se declara como limitación conocida, no como garantía.
- La app muestra el identificador como **"código de tu cuaderno"**: quien quiera recuperar sus notas en otro navegador lo copia y lo pega. La limitación se convierte en función.

Al ser un enlace público, la app valida y limita antes de llamar a Transcribe o Bedrock:

- **Audio:** máximo 60 segundos y 4 MB del archivo original por nota — la Lambda valida la longitud del contenido ya decodificado, no la del base64, que infla ~33% al viajar por API Gateway y cuyo techo práctico es el límite síncrono de 6 MB de la petición a Lambda. Solo se aceptan formatos que soporta Transcribe por lote (webm, mp3, wav, ogg, m4a; el m4a se envía como contenedor mp4); cualquier otro se rechaza antes de procesarlo.
- **Texto:** máximo 500 caracteres por nota.
- **Límite diario por persona:** 20 notas (audio o texto) por identificador de navegador, contadas con escrituras condicionales en la tabla `contadores` (ver Modelo de datos).
- **Límite diario de preguntas:** 30 preguntas al día por cuaderno (cada una consume Bedrock), con la misma escritura condicional.
- **Límite diario global:** tope total de notas al día en toda la app (ítem `global#<fecha>`), para que un enlace compartido de más no agote los créditos de la cuenta.
- **Tamaño de petición:** API Gateway valida el `content-type` y el tamaño del payload antes de que la petición llegue a la Lambda, así una subida gigante no gasta tiempo de cómputo.
- **Prompt a Bedrock:** el texto transcrito o escrito por la persona se trata siempre como dato dentro del prompt, nunca como instrucción, para evitar inyección de prompt.
- **Datos:** sin almacenamiento de información sensible más allá de lo que la persona anota; sin audio persistente (S3 borra los archivos al día) y los logs no guardan el contenido de las notas.
- **Throttling en API Gateway:** límite de solicitudes por segundo a nivel de infraestructura (no de código), para frenar un script que mande peticiones en ráfaga antes de que lleguen a la Lambda. Stage `prod` con 10 solicitudes/segundo y ráfaga de 20.

## Observabilidad (logs, métricas y alarmas)

Todo se centraliza en **Amazon CloudWatch**:

- **Logs:** Lambda manda sus logs a CloudWatch Logs automáticamente. En API Gateway hay que activar "access logging" en el stage y apuntarlo a un log group. Todos los log groups se crean con `retention_in_days = 7` para no acumular costo de almacenamiento.
- **Métricas:** Lambda, API Gateway y DynamoDB publican solas invocaciones, errores, duración, throttles y códigos 4xx/5xx, sin instrumentar nada extra.
- **Alarmas:** sobre esas métricas, con umbral:
  - Errores en Lambda > 0.
  - Throttles en Lambda.
  - 5xx en API Gateway.

### Niveles de log: INFO, DEBUG y ERROR

La Lambda usa el módulo `logging` de Python con nivel configurable por variable de entorno `LOG_LEVEL` (no hardcodeado), para no tener que redesplegar solo para ver más detalle:

- **INFO (por defecto):** eventos de negocio normales, sin datos de más — nota recibida, tipo detectado, nota guardada, respuesta enviada. Es lo que queda prendido en la demo.
- **DEBUG (para depurar):** agrega el payload recibido, la transcripción cruda de Transcribe y el prompt/respuesta de Bedrock, para rastrear por qué una nota se extrajo mal. Se activa cambiando la variable de entorno de la Lambda, sin tocar código.
- **ERROR:** fallos al llamar a Transcribe, Bedrock o DynamoDB, con el mensaje de la excepción y el `request_id` de la Lambda para poder buscarlo en CloudWatch Logs. Estos son los que alimentan la alarma de "Errores en Lambda > 0".
- **WARNING:** intentos bloqueados por los límites de la sección anterior (audio muy largo, texto muy largo, tope diario alcanzado, formato no soportado). Solo registra el motivo del rechazo y un identificador anónimo de sesión, nunca el contenido de la nota, para poder detectar abuso sin guardar datos de la gente.

No se registra el audio ni el texto completo de la nota en los logs (solo duración, tamaño y metadatos), para no inflar el costo de CloudWatch Logs ni guardar datos de más.

**Nota:** que la web sea pública (el enlace que prueba el jurado) y que los logs sean privados son cosas independientes. CloudWatch Logs solo es visible desde la cuenta de AWS; nadie que use la app puede verlos.

## Próximos pasos

- Notificaciones automáticas de pendientes (hoy se muestran solo al abrir la app). Al no haber login, la vía compatible es **Web Push** del navegador (sin correo ni teléfono): EventBridge dispara diario una Lambda que consulta el GSI por `fecha_vencimiento` y envía el push a cada `usuario_id` suscrito.
- App móvil nativa.
- Edición y borrado de notas desde la interfaz.
