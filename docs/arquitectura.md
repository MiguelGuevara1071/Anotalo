# Arquitectura de Anótalo

Decisiones de diseño y contrato de la API. El modelo de datos detallado, los costos, la observabilidad y los comandos viven en el [README](../README.md); este documento es la fuente de verdad del diseño antes de escribir infraestructura.

![Arquitectura de Anótalo](arquitectura.png)

Navegador (web responsiva en Astro) → **API Gateway (HTTP API)** → **Lambda (Python)** → **S3** (audio temporal) / **Transcribe** (voz a texto) / **Bedrock Nova Micro** (extracción) → **DynamoDB** (notas y contadores). Publicación del frontend en **Amplify Hosting**. Todo en la región asignada del proyecto.

## Flujo por tipo de nota

**Texto:** `POST /notas` → validaciones → contadores → Bedrock extrae → ítem con `estado = "borrador"` → respuesta con el borrador → la persona confirma (`PATCH`) → `estado = "activo"`.

**Voz:** `POST /notas/audio` → validaciones → contadores → decodificar base64 y subir a S3 → arrancar trabajo de Transcribe → `202` con `job_id` → el frontend consulta `GET /transcripcion/{job_id}` hasta que la Lambda, al ver el trabajo completado, obtiene el texto, pasa por Bedrock, crea el borrador y devuelve el mismo objeto que la vía texto. La Lambda nunca bloquea esperando a Transcribe.

**Pregunta:** `POST /preguntas` → validación → contador de preguntas → Bedrock responde usando como contexto únicamente las notas `activo` del cuaderno → respuesta.

## Decisiones de diseño

1. **Lambda Event Functions, Python, On-Demand.** Backend entero en una sola función que despacha por ruta: tráfico de hackathon impredecible, escala a cero, costo casi nulo. No hay señal de tráfico continuo que justifique Managed Instances, ni deseo de fragmentar en varias funciones un backend de este tamaño.
2. **HTTP API de API Gateway, no REST API.** Mismo HTTPS y CORS con ~70% menos costo por petición y menor latencia. No se usan API keys, usage plans ni validación de esquemas de API Gateway (las reglas de negocio — cabecera, longitudes, duración, formato — las valida la Lambda; la pasarela solo rechaza por tamaño y `content-type` antes de invocarla); si algún día hace falta WAF sobre el API, se migra ese punto concreto.
3. **Sin cuentas: cuaderno por cabecera.** El frontend genera un UUID (`crypto.randomUUID()`), lo guarda en `localStorage` y lo envía en la cabecera `x-cuaderno-id` de toda solicitud; la Lambda lo valida y lo usa como `usuario_id`. Es aislamiento práctico (el UUID es secreto), no una garantía del servidor: limitación declarada en el README.
4. **Borrador persistente antes de guardar.** Bedrock interpreta y la nota queda en DynamoDB con `estado = "borrador"`; solo el `PATCH` de confirmación la pasa a `activo`. Sobrevive al refresco de la página y la trazabilidad queda en la tabla. Los borradores solos expiran por TTL (`expira_en` = creación + 24 h), que Terraform habilita; las notas confirmadas no llevan el atributo y no expiran.
5. **Transcribe asíncrono con polling.** Por lote exige el medio en S3, así que hay un bucket temporal con ciclo de vida de borrado a 1 día. El frontend consulta el estado; el trabajo se registra contra el cuaderno que lo creó y el polling de otro cuaderno recibe `404`, sin exponer transcripciones ajenas. La asociación `job_id → cuaderno` (y, al completarse, `job_id → nota_id` del borrador creado) se guarda como ítem interno de la tabla `notas` con `nota_id = job#<job_id>` y `expira_en` a 24 h: es lo que respalda ese `404` y la idempotencia del polling repetido.
6. **Bedrock Nova Micro para extracción.** El texto de la persona entra al prompt siempre como dato entre delimitadores, nunca como instrucción (mitigación de inyección de prompt). La respuesta se exige en JSON y se valida antes de guardar; ante JSON inválido, reintento único y luego `502`.
7. **Contadores antes de cualquier gasto.** Orden unificado para texto, audio y preguntas: validar payload → `UpdateItem` condicional (`ADD valor :uno` con la condición `attribute_not_exists(valor) OR valor < :tope`, que crea el ítem del día cuando todavía no existe y nunca deja pasar el tope) sobre el contador que aplique (usuario y global para notas; preguntas para consultas) → solo entonces Bedrock o S3 + Transcribe. El consumo se registra en la solicitud que dispara el costo (Bedrock en texto y preguntas; Transcribe en audio), no al confirmar el borrador; un fallo posterior de Bedrock o Transcribe no devuelve el consumo.
8. **Borrado lógico.** Eliminar es poner `estado = "eliminado"`, no `DeleteItem`: sin costo extra y con la lista siempre filtrable por estado.
9. **Sin servicios globales ni de otra región.** Sin CloudFront ni Lambda@Edge (excluidos del plan): el frontend sale directo de Amplify Hosting y el API vive en la región asignada del proyecto. Todos los recursos regionales se crean solo en esa región.
10. **Observabilidad mínima y sin datos de personas.** CloudWatch con retención de 7 días, nivel de log por `LOG_LEVEL` (INFO por defecto), alarmas de errores/throttles/5xx, y nunca el contenido de notas ni audio en logs.

## Contrato de la API

### Convenciones

- Base: `https://{api-id}.execute-api.{region}.amazonaws.com/prod` (salida `api_url` de Terraform, y valor de `VITE_API_URL` del frontend).
- Todas las rutas exigen la cabecera `x-cuaderno-id` con UUID válido; sin ella o mal formada → `400 CUADERNO_INVALIDO`.
- Cuerpos `application/json` (UTF-8). El audio viaja en base64 dentro del JSON.
- Respuestas siempre JSON. Errores con forma única:

```json
{ "error": { "codigo": "LIMITE_DIARIO", "mensaje": "Ya registraste tus 20 notas de hoy." } }
```

| HTTP | Cuándo | Códigos posibles |
|---|---|---|
| `400` | Validación de cabecera o payload | `CUADERNO_INVALIDO`, `TEXTO_VACIO`, `TEXTO_MUY_LARGO`, `PREGUNTA_VACIA`, `PREGUNTA_MUY_LARGA`, `AUDIO_MUY_LARGO`, `FORMATO_NO_SOPORTADO` |
| `404` | Nota o trabajo inexistente, o de otro cuaderno | `NOTA_NO_ENCONTRADA`, `TRANSCRIPCION_NO_ENCONTRADA` |
| `409` | Acción inválida para el estado actual | `ACCION_INVALIDA` |
| `413` | Payload mayor a lo permitido | `PAYLOAD_GRANDE` |
| `429` | Límites diarios o throttle del stage | `LIMITE_DIARIO`, `LIMITE_PREGUNTAS`, `CUPO_GLOBAL` |
| `500` | Error interno | `ERROR_INTERNO` |
| `502` | Fallo de Bedrock o Transcribe | `PROVEEDOR_INDISPONIBLE` |

### Objeto `nota`

```json
{
  "nota_id": "1699999999#0f8a7b6c-1111-4222-8333-444455556666",
  "tipo": "me_deben",
  "persona": "Juan",
  "detalle": "Le presté 50 mil",
  "valor": 50000,
  "fecha_vencimiento": "2026-02-14",
  "estado": "borrador",
  "creado_en": "2026-02-07T18:30:00Z",
  "origen": "texto"
}
```

`tipo`: `me_deben` / `debo` / `recordatorio`. Opcionales ausentes cuando no aplican (`persona`, `valor`, `fecha_vencimiento`); `estado`: `borrador` / `activo` / `resuelto` / `eliminado`; `origen`: `texto` / `audio`.

### `POST /notas` — nota de texto

Request:

```json
{ "texto": "le presté 50 mil a Juan, me paga el viernes" }
```

Validaciones: texto no vacío, ≤ 500 caracteres. Flujo: contadores → Bedrock → borrador. Respuesta `200` con el objeto `nota` en `estado = "borrador"`. Errores: `400`, `429`, `502`.

### `POST /notas/audio` — nota de voz

Request:

```json
{
  "audio_base64": "<audio codificado en base64>",
  "formato": "webm",
  "duracion_seg": 47
}
```

Validaciones: formato en `webm|mp3|wav|ogg|m4a` — Transcribe por lote admite los cinco; el m4a se envía con `MediaFormat` de contenedor `mp4` —; duración ≤ 60 s; archivo original ≤ 4 MB, validado por la Lambda sobre la longitud del contenido ya decodificado (no sobre la del base64, que infla ~33% y cuyo techo práctico es el límite síncrono de 6 MB de la petición a Lambda). Flujo: contadores → subir a S3 con llave `{usuario_id}/{job_id}.{ext}` → registrar el ítem interno `job#<job_id>` con el cuaderno y TTL de 24 h → `start_transcription_job`. Respuesta:

```json
{ "job_id": "b3c2d1e4-..." }
```

con estado `202`. Errores: `400`, `413`, `429`, `502`.

### `GET /transcripcion/{job_id}` — estado del audio

Respuestas:

```json
{ "estado": "en_progreso" }
```

```json
{
  "estado": "completado",
  "nota": {
    "nota_id": "1699999999#0f8a7b6c-1111-4222-8333-444455556666",
    "tipo": "me_deben",
    "persona": "Juan",
    "detalle": "Le presté 50 mil",
    "valor": 50000,
    "fecha_vencimiento": "2026-02-14",
    "estado": "borrador",
    "creado_en": "2026-02-07T18:30:00Z",
    "origen": "audio"
  }
}
```

Al primer `completado` la Lambda crea el borrador, y la idempotencia es atómica, no de código bien intencionado: fija la `nota_id` en el ítem interno `job#<job_id>` con una actualización condicionada (`attribute_not_exists(nota_id)`); solo la invocación que gana esa condición ejecuta Bedrock y crea el borrador, y cualquier consulta concurrente o repetida pierde la condición, no gasta Bedrock y devuelve el borrador ya existente. Errores: `404` (job ajeno o inexistente), `502`.

### `GET /notas` — lista del cuaderno

Respuesta `200`:

```json
{
  "notas": [
    {
      "nota_id": "1699999999#0f8a7b6c-1111-4222-8333-444455556666",
      "tipo": "me_deben",
      "persona": "Juan",
      "detalle": "Le presté 50 mil",
      "valor": 50000,
      "fecha_vencimiento": "2026-02-14",
      "estado": "activo",
      "creado_en": "2026-02-07T18:30:00Z",
      "origen": "texto"
    }
  ]
}
```

Solo notas del cuaderno de la cabecera, con `estado` en `borrador` / `activo` / `resuelto` (nunca `eliminado`), orden descendente por `nota_id` (`ScanIndexForward = false`), tope de 50 ítems. Incluye borradores para que la confirmación pendiente sobreviva a un refresco.

### `GET /vence-hoy` — pantalla de inicio

Respuesta `200` igual a `GET /notas`, con las notas cuyo `fecha_vencimiento` coincide con la fecha local del navegador de la persona (cabecera `x-fecha-local`, ver Límites). La consulta usa el GSI por `fecha_vencimiento` y filtra por el cuaderno de la cabecera y por `estado = "activo"`: sin ese filtro, borradores y resueltas con fecha del día colarían como vencimientos.

### `POST /preguntas` — consultar los pendientes

Request:

```json
{ "texto": "¿cuánto me debe Juan?" }
```

Validaciones: texto no vacío y ≤ 300 caracteres. Flujo: contador de preguntas (30 al día) → recuperar las notas `activo` del cuaderno → Bedrock responde usando esas notas como contexto y el texto de la persona como dato, nunca como instrucción. Respuesta `200`:

```json
{ "respuesta": "Juan te debe 50 mil, con vencimiento el 2026-02-14." }
```

Errores: `400`, `429`, `502`.

### `PATCH /notas/{nota_id}` — acciones sobre una nota

Request:

```json
{ "accion": "confirmar" }
```

Acciones: `confirmar` (`borrador` → `activo`), `resolver` (`activo` → `resuelto`), `eliminar` (cualquier estado → `eliminado`; el frontend la presenta como «descartar» cuando la nota todavía es borrador, pero es la misma acción). Respuesta `200` con el objeto `nota` actualizado. Errores: `404`, `409` cuando la acción no aplica al estado actual.

## Límites y control de abuso

| Regla | Valor | Código de error |
|---|---|---|
| Texto por nota | ≤ 500 caracteres, no vacío | `TEXTO_VACIO` / `TEXTO_MUY_LARGO` |
| Duración de audio | ≤ 60 s | `AUDIO_MUY_LARGO` |
| Tamaño de audio | ≤ 4 MB del archivo original, medido sobre los bytes decodificados | `PAYLOAD_GRANDE` |
| Formatos de audio | webm, mp3, wav, ogg, m4a (m4a viaja a Transcribe como contenedor mp4) | `FORMATO_NO_SOPORTADO` |
| Notas por cuaderno al día | 20 | `LIMITE_DIARIO` |
| Preguntas por cuaderno al día | 30 | `LIMITE_PREGUNTAS` |
| Tope global diario de la app | variable `tope_global_notas_al_dia` (Terraform) | `CUPO_GLOBAL` |

El `413 PAYLOAD_GRANDE` lo emite la Lambda cuando el audio excede 4 MB dentro de una petición que la pasarela sí aceptó; los payloads mayores al límite de API Gateway los rechaza la propia pasarela con su cuerpo de error propio.

API Gateway valida `content-type` y tamaño del payload antes de llegar a la Lambda, y el stage lleva throttling por segundo. El texto de la persona nunca entra al prompt de Bedrock como instrucción, y los logs no registran contenido de notas.

Los «días» de los contadores y la fecha de «vence hoy» los determina la **fecha local del navegador de la persona**, enviada en la cabecera `x-fecha-local: YYYY-MM-DD` de cada petición (el frontend usa `new Date().toLocaleDateString('sv')`, que da `YYYY-MM-DD` nativo en todos los navegadores). La Lambda la lee directamente: funciona igual para Colombia, México, España o cualquier otro país. Si la cabecera no llega, cae al cálculo con `TZ_APP` (`America/Bogota` por defecto) como respaldo. Los topes por cuaderno (20 notas, 30 preguntas) también llegan como variables de Terraform.

## Fuera de alcance (decisiones de "no")

Sin login ni Cognito, sin CloudFront ni Lambda@Edge, sin EC2/RDS/OpenSearch, sin colas ni Step Functions (el polling HTTP basta), sin APIs adicionales más allá de las siete rutas de este contrato. Edición de campos de una nota y notificaciones Web Push quedan como próximos pasos declarados en el README.
