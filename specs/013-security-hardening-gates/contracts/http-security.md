# Contrato: controles de frontera del canal web (bloque B)

Amplía los contratos de specs 001, 003 y 004. Lo no mencionado aquí no cambia.

## Orden de evaluación de cada petición

```text
1. ¿Es GET /health o GET /v1/health?    → sí: sigue sin más controles (spec 004)
2. ¿Autenticación activada y X-API-Key ≠ clave?  → 401 unauthorized   (sin leer el cuerpo)
3. ¿Cuerpo > 262 144 bytes?               → 422 payload_too_large (corta al byte 262 145)
4. Validación Pydantic (tipos, extra, max_length) → 400 / 422 (abajo)
5. Caso de uso                            → 2xx / 404 / 409 / 422
*  Cualquier excepción no prevista en 1–5 → 500 internal_error
```

## Autenticación opcional

| `INCIDENTOPS_API_KEY` (recortada) | Efecto |
|---|---|
| ausente o vacía | desactivada: comportamiento idéntico al actual; `X-API-Key` se ignora |
| 1–15 caracteres | la composición falla; uvicorn no arranca. El mensaje nombra `INCIDENTOPS_API_KEY` y `16`, nunca el valor |
| ≥ 16 caracteres | toda ruta salvo las dos sondas exige `X-API-Key` igual byte a byte (`hmac.compare_digest`) |

Rutas protegidas con la clave activada: `POST /v1/triage`, `POST /api/v1/incidents/triage`,
`GET /api/v1/incidents/summary`, `POST /api/v1/incidents`,
`GET /api/v1/incidents/{incident_id}/sla`, `/docs`, `/redoc`, `/openapi.json` y toda ruta
inexistente o con método no permitido.

```http
HTTP/1.1 401 Unauthorized
content-type: application/json

{"error": {"code": "unauthorized", "message": "Falta la clave de API o no es válida."}}
```

OpenAPI declara `securitySchemes.ApiKeyHeader` (`in: header`, `name: X-API-Key`).

## Límites de entrada

| Entrada | Tope | Respuesta |
|---|---|---|
| cuerpo | 262 144 bytes | `422` `{"error":{"code":"payload_too_large","message":"El cuerpo supera los 262144 bytes."}}` |
| `reports` (triaje y alias) | 20 | `422` `invalid_payload`, `field="reports"` |
| `reports[i].raw_text` | 4 000 caracteres | `422` `invalid_payload`, `field="reports[i].raw_text"` |
| `raw_text` (creación) | 4 000 caracteres | `422` `invalid_payload`, `field="raw_text"` |
| `title` (creación) | 200 caracteres | `422` `invalid_payload`, `field="title"` |
| `incident_id` (creación y ruta SLA) | 64 caracteres | `422` `invalid_payload`, `field="incident_id"` |

Mensaje de los campos: `"El campo supera los N caracteres."`, el mismo de spec 003.
`StrictStr` se mantiene: un tipo erróneo sigue siendo `400 invalid_payload`. Los códigos
`400` de spec 001 no cambian: JSON inválido, campo desconocido o reservado.

**Enmiendas**:

- spec 001: los topes del triaje sustituyen al `413` pendiente;
- spec 003: el `raw_text` de creación baja de 5 000 a 4 000 en los tres canales.

## Errores internos

Cuerpo exacto, sin cambios:

```json
{"error": {"code": "internal_error", "message": "Error interno al procesar la petición."}}
```

- Aplica también a excepciones dentro del middleware de autenticación y tope.
- Registro: `Fallo interno en <MÉTODO> <ruta>: <TipoDeExcepción>`. Nunca el mensaje de la
  excepción, la traza, el cuerpo ni cabeceras.
- La aplicación se crea con `debug=False`.

## Registros

Un `401` registra `Acceso rechazado: <MÉTODO> <ruta> codigo=401`, sin la clave. Un `422` por
tamaño registra método, ruta y código.
