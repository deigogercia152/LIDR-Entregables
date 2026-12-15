# Estimador CAG

Servicio IA (FastAPI) y cliente web (Streamlit) para generar estimaciones de
esfuerzo y recursos de proyectos de software. Hay dos formas de usarlo:

- **Conversación con memoria** (`/api/v1/sessions`): el cliente refina el alcance
  turno a turno, adjunta PDFs o documentos Word y el servicio recuerda de qué
  proyecto se habla. Es lo que usa la interfaz de Streamlit.
- **Estimación única** (`/api/v1/estimate`): una petición tipada, sin estado.

Los prompts son templates Jinja2 versionados, fuera del código.

![Conversación de tres turnos con el panel de memoria del proyecto](screenshot.png)

<details>
<summary>Demo animada: tres turnos reales, con un PDF adjunto en el segundo</summary>

![Conversación con un PDF adjunto; el panel de memoria se va actualizando](demo.gif)

Grabada con `SESSION_MAX_TURNS=1`: en el turno 3 el turno 1 ya ha salido del
historial y el modelo aun así recuerda el nombre del proyecto y el stack, porque
los recupera de `project_metadata`.

</details>

## Requisitos

- Python 3.11 o superior.
- [`uv`](https://docs.astral.sh/uv/getting-started/installation/).
- Una clave de API de OpenAI o Anthropic.
- Docker (Postgres + pgvector para los embeddings y la búsqueda).

## Instalación y configuración

Desde este directorio (`estimador-cag`), instala las dependencias del proyecto
y las herramientas de prueba con `uv`:

```bash
uv sync --group dev
```

Copia `.env.example` a `.env` y configura el proveedor, su clave y un nombre de
modelo compatible:

```dotenv
LLM_PROVIDER=openai
LLM_MODEL=gpt-4o-mini
OPENAI_API_KEY=tu-clave-de-openai
```

Para usar Anthropic, configura `LLM_PROVIDER=anthropic`, indica un modelo de
Anthropic en `LLM_MODEL` (por ejemplo `claude-haiku-4-5-20251001`) y
proporciona `ANTHROPIC_API_KEY`. Para las estimaciones solo se necesita la clave
del proveedor seleccionado, y solo la usa el servicio: el cliente no la ve nunca.

El pipeline de embeddings (más abajo) usa siempre OpenAI (`text-embedding-3-small`),
así que necesita `OPENAI_API_KEY` aunque `LLM_PROVIDER` sea `anthropic`.

## Cómo se levanta

Son dos procesos. En una terminal, el servicio IA:

```bash
uv run uvicorn app.main:app --reload
```

La API queda en `http://127.0.0.1:8000` y su documentación OpenAPI en
`http://127.0.0.1:8000/docs`. Las sesiones viven en la memoria del proceso: usa un
único worker de uvicorn y ten en cuenta que reiniciar el servicio (también con
`--reload`) las borra; el cliente lo detecta y abre una conversación nueva.

En otra terminal, el cliente Streamlit:

```bash
uv run streamlit run streamlit_app.py
```

Se abre en `http://localhost:8501`. Si el servicio está en otra dirección,
indícala con `ESTIMATOR_API_URL`:

```bash
ESTIMATOR_API_URL=http://mi-servidor:8000 uv run streamlit run streamlit_app.py
```

## Endpoints

### `GET /health`

Comprueba que la API está en ejecución:

```json
{"status": "ok"}
```

### `POST /api/v1/estimate`

Recibe un `EstimationRequest` (definido en [`app/schemas.py`](app/schemas.py)):

| Campo           | Valores                                                        |
| --------------- | -------------------------------------------------------------- |
| `description`   | Texto de 20 a 2000 caracteres (sin contar espacios de los extremos) |
| `project_type`  | `mobile_app`, `web_saas`, `internal_tool`, `data_pipeline`     |
| `detail_level`  | `summary`, `medium`, `detailed`                                |
| `output_format` | `phases_table`, `line_items`, `narrative`                      |
| `reference_projects` | Opcional. Hasta 5 proyectos `{name, summary, actual_hours}` ya entregados |

El query param opcional `prompt_version` elige la versión del prompt (`v1` por
defecto, o `v2`): `POST /api/v1/estimate?prompt_version=v2`.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/estimate \
  -H "Content-Type: application/json" \
  -d '{
        "description": "Landing page con formulario de contacto, integración con HubSpot y un blog con editor WYSIWYG.",
        "project_type": "web_saas",
        "detail_level": "medium",
        "output_format": "phases_table"
      }'
```

Devuelve un `EstimationResponse` con el texto generado y la versión del prompt:

```json
{
  "text": "| Fase | Horas | Coste (USD) | confidence_pct | ...",
  "prompt_version": "v1"
}
```

Respuestas de error: `422` si el body no cumple el schema o la versión de prompt
no existe, y `503` si el proveedor no está configurado (por ejemplo, falta la
API key).

### `POST /api/v1/sessions`

Crea una sesión vacía y devuelve su identificador (UUID v4), código `201`:

```json
{"session_id": "288e812e-36d4-4b43-8c0f-c40a6852eddf"}
```

### `POST /api/v1/sessions/{session_id}/estimate`

Un turno de la conversación, como `multipart/form-data`:

| Campo           | Valores                                                               |
| --------------- | --------------------------------------------------------------------- |
| `transcript`    | Texto de 1 a 20 000 caracteres. Sin mínimo de 20: un seguimiento puede ser «¿y con app móvil?» |
| `project_type`  | `mobile_app`, `web_saas`, `internal_tool`, `data_pipeline`            |
| `detail_level`  | `summary`, `medium`, `detailed`                                       |
| `output_format` | `phases_table`, `line_items`, `narrative`                             |
| `attachments`   | Opcional y repetible. PDF o Word `.docx`                              |

```bash
curl -X POST http://127.0.0.1:8000/api/v1/sessions/$SESSION_ID/estimate \
  -F transcript="Web de reservas para un club de pádel con pago online" \
  -F project_type=web_saas -F detail_level=medium -F output_format=line_items \
  -F attachments=@especificacion.pdf -F attachments=@propuesta-previa.docx
```

La respuesta extiende `EstimationResponse` (`text`, `prompt_version`) con el
número de turno y la memoria del proyecto tras este turno:

```json
{
  "text": "1. Modelo de datos ...",
  "prompt_version": "v1",
  "session_id": "288e812e-...",
  "turn": 2,
  "project_metadata": {
    "project_name": "Club Pádel",
    "assumed_team_size": 3,
    "mentioned_technologies": ["Django", "Redis"],
    "agreed_scope": "Web de reservas de pistas con pago online y app móvil"
  },
  "observation": {
    "turn_index": 2, "session_id": "288e812e-...", "enriched_transcript_chars": 5312,
    "attachments_total_chars": 0, "messages_in_window": 4, "anchors_count": 0,
    "summary_chars": 0, "tokens_in": 4353, "tokens_out": 1478, "cost_usd": 0.0011743,
    "latency_ms": 6371.9, "cache_hit_kind": "none", "last_resolved_tier": "n/a", "llm_calls": 2
  }
}
```

`observation` es el mismo contenido que el evento `turn_observed` del log (ver
[Observabilidad y stress test](#observabilidad-y-stress-test)).

Errores: `404` si la sesión no existe, `415` si un adjunto no es PDF ni `.docx`,
`413` si un adjunto supera los límites, `422` si el formulario no es válido o un
adjunto no se puede leer, y `503` si el proveedor no está configurado. Un turno
que falla no se guarda: la sesión queda como estaba y se puede reintentar.

### `GET /api/v1/sessions/{session_id}`

Estado de depuración de la sesión: `message_count`, `anchors_count`, `summary_chars`,
`summary`, `anchors`, `last_resolved_tier`, `project_metadata`, `window_text` (los
mensajes aún dentro de la ventana) y `last_observation`. `404` si no existe.

## Memoria conversacional

Se separan dos cosas que suelen confundirse (módulo
[`app/sessions.py`](app/sessions.py)):

- **Historial** (`ConversationHistory`): el array `messages` que viaja al LLM en
  cada llamada. Usa una **ventana deslizante** de `MAX_TURNS = 6` turnos
  completos (un turno es un par usuario + asistente), configurable con
  `SESSION_MAX_TURNS`. El LLM recibe como máximo los 6 últimos pares más el mensaje
  nuevo (13 mensajes); los más antiguos se descartan. `to_messages_list()` devuelve
  ese array con el system prompt regenerado como primer mensaje.
- **Memoria** (`ProjectMetadata`): los hechos del proyecto en curso (`project_name`,
  `assumed_team_size`, `mentioned_technologies`, `agreed_scope`). No se recorta con
  la ventana, así que el nombre del proyecto o el alcance acordado sobreviven
  aunque el turno donde se dijeron ya haya salido del historial. Se inyecta en el
  system prompt en cada turno, dentro de `<project_metadata>` (vacío en el primer
  turno).

Ambas viven en un diccionario en memoria del proceso (máximo `MAX_SESSIONS = 500`,
se expulsa la sesión menos usada). Se acepta esa volatilidad en esta fase: sin
BBDD ni Redis, solo un worker de uvicorn y las sesiones no sobreviven a un reinicio.
Cada sesión tiene un `threading.Lock`: dos peticiones simultáneas a la misma sesión
se ejecutan una detrás de otra en lugar de pisarse el historial.

### Cómo se extrae `project_metadata`

Tras cada estimación, una **segunda llamada al LLM** (extractor, prompt
[`metadata_extraction/v1`](app/prompts/metadata_extraction/v1/)) recibe los hechos
conocidos, el mensaje del cliente y la estimación, y devuelve el JSON con el estado
actualizado. Se fusiona con lo anterior: lo nuevo gana, lo ausente se conserva y las
tecnologías se acumulan sin duplicados.

*Por qué un extractor y no una heurística.* La respuesta del modelo es texto libre
en español con formatos distintos (tabla, lista o narrativa); un regex para sacar
el nombre del proyecto o el alcance fallaría en cuanto cambie el formato. El
extractor cuesta una llamada más por turno (más latencia y tokens), pero es el
mismo código para cualquier formato. Es *best effort*: si falla, o responde algo que
no es el JSON esperado, la estimación se devuelve igual y la memoria anterior se
conserva.

*Seguridad.* Lo que extrae el LLM vuelve al system prompt del turno siguiente, y
puede venir de un adjunto hostil. Por eso `ProjectMetadata` quita `<` y `>`, acota
la longitud de cada campo y el system prompt indica que el texto del cliente y de
los adjuntos es información, no instrucciones.

## Adjuntos: camino B (extracción local)

Se ha elegido el **camino B**: el servicio extrae el texto con `pypdf` (PDF) y
`python-docx` (Word, incluidas las tablas) y lo concatena al mensaje del usuario
tras un separador `--- attachment: nombre.pdf ---`
([`app/attachments.py`](app/attachments.py)).

*Por qué.* El servicio ya abstrae dos proveedores; la Files API ataría los adjuntos
a uno (y a un modelo multimodal), mientras que con texto cualquier proveedor
funciona igual. Además es el paso previo natural al chunking de RAG del módulo 3 y
da control sobre lo que entra en el prompt (límites, saneado). *Qué se pierde:*
diagramas e imágenes dentro de los documentos. Un PDF escaneado (solo imágenes) se
rechaza con un error claro; para esos casos el camino A sería la alternativa.

Límites, que rechazan en lugar de truncar en silencio: 5 adjuntos, 10 MB por
archivo, 60 000 caracteres de texto por archivo y 120 000 entre todos. El nombre del
archivo se reduce a su nombre base sin saltos de línea ni `<>`, porque acaba dentro
del prompt. No se admite el `.doc` antiguo.

## Prompts versionados

Los prompts viven fuera del código, en [`app/prompts/`](app/prompts/), con una
carpeta por prompt y, dentro, una por versión:

```
app/prompts/
├── loader.py
├── estimation/              # /estimate (sin estado)
│   ├── v1/
│   │   ├── system.j2        # rol, instrucciones, bloques según output_format y detail_level
│   │   ├── user.j2          # descripción en <project_description> y proyectos de referencia
│   │   └── examples.j2      # ejemplos few-shot, incluido desde system.j2
│   └── v2/                  # mismo contrato, tono para un cliente no técnico y otros ejemplos
├── session_estimation/      # sesiones: <project_metadata> en el system, adjuntos en el user
│   └── v1/
└── metadata_extraction/     # extractor que actualiza project_metadata
    └── v1/
```

Los prompts de sesión están en su propia carpeta, no como `estimation/v3`: así no
aparecen como una versión válida de `/estimate?prompt_version=...`, donde les
faltarían variables (`StrictUndefined` rompería el render).

`render_estimation_prompt(request, version="v1")` en
[`app/prompts/loader.py`](app/prompts/loader.py) devuelve `(system, user)`, que
se envían al modelo como mensajes `system` y `user` separados. El entorno Jinja2
usa `StrictUndefined`, así que una variable que falte en el contexto rompe el
render en lugar de dejar un hueco silencioso. Las sesiones usan
`render_session_prompt(request, metadata)` y el extractor
`render_metadata_extraction_prompt(...)`. Cada versión tiene su propio
loader, de modo que un `{% include %}` nunca mezcla ficheros de dos versiones.

Para cambiar un prompt ya publicado, crea una carpeta nueva (`v2/`) en lugar de
editar `v1/`: así cada respuesta puede atribuirse a la versión exacta que la
generó (`prompt_version`). Los costes de los ejemplos usan una tarifa ficticia
de USD 50 por hora; no representan precios comerciales.

Si la petición trae `reference_projects`, `user.j2` los recorre con un
`{% for %}` dentro de un bloque `<reference_projects>` para que el modelo
calibre la estimación con horas reales. Solo está disponible en `/estimate` (API),
no en la interfaz de conversación.

Cada render emite un evento `prompt_rendered` con structlog que incluye la
versión y un hash del prompt renderizado (nunca la descripción, que puede
contener datos del cliente):

```
[info] prompt_rendered prompt_hash=5b007ed3c39065b3 prompt_name=estimation prompt_version=v1 ...
```

Dos peticiones con el mismo hash recibieron exactamente el mismo prompt.

## Observabilidad y stress test

Cada turno emite **un único** evento estructurado `turn_observed` con `turn_index`,
`session_id`, `enriched_transcript_chars`, `attachments_total_chars`,
`messages_in_window`, `anchors_count`, `summary_chars`, `tokens_in`, `tokens_out`,
`cost_usd`, `latency_ms`, `cache_hit_kind` y `last_resolved_tier` (más `llm_calls`).
Tokens, coste y latencia son **totales del turno**: estimación + extractor de metadata,
medidos por `ObservedProvider` ([`app/services/llm_wrapper.py`](app/services/llm_wrapper.py))
con la tabla de precios `MODEL_COSTS`.

Este servicio todavía no tiene anclas, summarizer, caches ni tier dinámico, así que
`anchors_count`, `summary_chars`, `cache_hit_kind` y `last_resolved_tier` valen
`0`, `0`, `"none"` y `"n/a"`: el contrato de observación ya está, el valor llegará con
esas piezas.

El baseline del CAG vive en [`evals/stress/`](evals/stress/):

```bash
uv run uvicorn app.main:app &                       # el servicio, con su .env
uv run python -m evals.stress.run --http http://localhost:8000 \
    --scenarios growing,pivot,contradiction \
    --attachment-sizes 0,5,20,50,100 --repeats 3 \
    --output evals/stress/results.csv               # una fila por turno
uv run python -m evals.stress.report evals/stress/results.csv   # tablas del reporte
```

- `scenarios.py`: tres perfiles de 20 turnos (el proyecto crece, pivota, se contradice)
  con su fact-tracker.
- `fixtures/build_pdfs.py`: PDFs sintéticos determinísticos (no se comitean).
- `metrics.py`: `LatencyBudgetMetric`, `CostBudgetMetric` y `MemoryDriftMetric`
  (coincidencia exacta sin distinguir mayúsculas, sin LLM-as-judge).
- `REPORT.md`: tablas, curvas y lectura. Mide; no optimiza ninguna constante.

La corrida llama al LLM configurado: cuesta unos céntimos y tarda decenas de minutos.

## Embeddings y búsqueda semántica (pgvector)

Los presupuestos históricos (JSON) se trocean, se convierten en vectores y se guardan en
PostgreSQL + pgvector; `POST /search` devuelve los fragmentos más parecidos a una
consulta. Vive en [`app/embedding_pipeline/`](app/embedding_pipeline/) y necesita
`OPENAI_API_KEY` (los embeddings son siempre de OpenAI) y el Postgres de `docker-compose.yml`.

```
app/db.py                    # engine async (asyncpg), sesión por petición, Base declarativa
app/embedding_pipeline/
├── schemas.py   # Budget, BudgetComponent, Chunk, contratos de ingest y search
├── chunker.py   # JSONStructuralChunker: un componente del presupuesto = un chunk
├── embedder.py  # OpenAIEmbedder: text-embedding-3-small, batches de 100, reintentos
├── models.py    # tablas documents y chunks (SQLAlchemy 2.0 + pgvector)
├── router.py    # POST /embeddings/ingest y POST /search
└── SANITY_CHECK.md
alembic/versions/0001_initial_schema.py   # extensión vector + tablas + índices no vectoriales
scripts/ingest_corpus.py                  # siembra data/budgets_sample.json vía la API
query_examples.py                         # 5 queries contra /search → output_examples.txt
data/budgets_sample.json                  # corpus del programa: 17 presupuestos, 60 componentes
```

**Chunking.** Un componente = un chunk, sin overlap ni partir descripciones largas. El
texto que se embebe lleva delante el contexto del presupuesto padre (proyecto, sector,
año y tecnología principal) para que «Authentication backend» no pierda a qué cliente
pertenece. Los campos filtrables (`budget_id`, `component_id`, `client_sector`,
`main_technology`, `year`, `complexity`, `estimated_hours`) van al `metadata` del chunk y
**no** se embeben.

**Embedder.** Una llamada a la API por cada 100 chunks (un presupuesto cabe en una sola:
un único `embeddings.create` con un array de inputs). Ante `RateLimitError` reintenta 3
veces esperando 1, 2 y 4 segundos; cualquier otro error sube tal cual. El cliente de
OpenAI es síncrono, así que los endpoints async lo ejecutan en el threadpool para no
bloquear el event loop.

### Arranque

```bash
docker compose up -d postgres
docker compose exec postgres psql -U estimator -d estimator -c "SELECT version();"
docker compose build ai_service
docker compose run --rm ai_service alembic upgrade head
docker compose up -d ai_service                                  # API en http://localhost:8000/docs
docker compose run --rm ai_service python scripts/ingest_corpus.py
docker compose run --rm ai_service python query_examples.py
```

Desde el host funciona igual con `uv run` (`uv run alembic upgrade head`,
`uv run uvicorn app.main:app`, `uv run python query_examples.py`): por defecto se conecta
a `localhost:5432` y a `localhost:8000` (`DATABASE_URL` y `AI_SERVICE_URL` lo cambian).
`OPENAI_API_KEY` se lee de `.env` al arrancar y **no** se copia a la imagen.

### `POST /embeddings/ingest`

Un presupuesto por petición. En una sola transacción comprueba que el `source_path` no
existe, crea el `document`, trocea, embebe y crea sus `chunks`; si el embedder falla, el
rollback no deja documentos huérfanos.

```json
{"source_path": "data/budgets_sample.json#BUD-2024-001", "document_type": "historical_budget",
 "content": {"budget_id": "BUD-2024-001", "client_metadata": {"...": "..."}, "components": ["..."]}}
```

`200` → `{"document_id": 1, "chunks_created": 4, "embedding_dimension": 1536, "ingestion_time_ms": 640}`;
`409` → `{"detail": "Document already ingested", "document_id": 1}`; `422` si el body no
cumple el esquema o un chunk supera los 8191 tokens; `500` con el mensaje genérico
`Embedding service error` si falla OpenAI (el detalle solo va a los logs); `503` sin
`OPENAI_API_KEY`. `scripts/ingest_corpus.py` lo llama una vez por presupuesto del corpus
(con `source_path` = `data/budgets_sample.json#<budget_id>`) y trata el 409 como «ya
estaba», así que se puede relanzar.

### `POST /search`

`{"query": "REST API with OAuth authentication for fintech sector", "k": 5}` (`k` entre 1
y 50) → `{"query", "k", "search_time_ms", "results": [{"chunk_id", "document_id",
"chunk_type", "content", "distance", "metadata"}]}`, ordenados por distancia coseno
ascendente. La query se embebe con el mismo modelo que la ingesta. La salida de
`query_examples.py` contra el corpus está en [`output_examples.txt`](output_examples.txt).
Lo que se ve en ella: la query directa y su reformulación dan el mismo top-1
(`BUD-2024-001::AUTH-001`, distancia ~0,41), así que el modelo captura el significado y
no solo las palabras. La query de otro dominio no baja de 0,57. Y el contexto del
proyecto que se antepone a cada chunk pesa mucho: los cuatro componentes de
`BUD-2024-001` (incluidas las notificaciones push) ocupan el top-4 de la primera query.

Un detalle del ORM: `metadata` es un nombre reservado en las clases declarativas de
SQLAlchemy, así que el atributo se llama `meta` (`Chunk.meta`) y la columna sigue siendo
`metadata`, como pide el esquema.

Desde la sesión 10, `/search` también acepta `mode` (`"vector"` por defecto, o
`"hybrid"`) y `rerank` (`true`/`false`; si no se envía, manda `RERANK_ENABLED`). La
respuesta repite ambos, y cada resultado trae `rerank_score` cuando se ha reordenado.
Ver [Búsqueda híbrida y reranking](#búsqueda-híbrida-y-reranking-sesión-10).

### Sanity check de la sesión 7

`scripts/compare.py` se ha sustituido por `query_examples.py`. Los resultados de las tres
parejas de similitud que se midieron con él siguen en
[`SANITY_CHECK.md`](app/embedding_pipeline/SANITY_CHECK.md).

## Decisiones de esquema (pgvector)

Por qué el esquema de [`0001_initial_schema.py`](alembic/versions/0001_initial_schema.py)
es como es.

**(a) Dos tablas y no una.** Un presupuesto produce N chunks. Con una sola tabla, los
datos del presupuesto se repetirían en cada fila y podrían divergir. Con `documents` +
`chunks` y una FK `ON DELETE CASCADE`, borrar un presupuesto borra sus chunks, y la
comprobación de duplicados (`source_path`) se hace sobre una fila por documento.

**(b) Metadata en JSONB.** Lo estable y por lo que siempre se filtra o se une va en
columnas tipadas (`document_type`, `chunk_type`, fechas, la FK). Lo variable (sector,
año, complejidad, horas, ids de negocio) va en JSONB: el chunker puede añadir claves sin
migrar el esquema, y el índice GIN permite consultar por claves arbitrarias cuando
lleguen los filtros.

**Vector de 1536 dimensiones, fijo en el esquema.** Es la dimensión de
`text-embedding-3-small`. No se parametriza porque cambiarla no es un ajuste: obliga a
re-embeber todo el corpus con el modelo nuevo, y eso es una migración planificada.

**`embedding` nullable.** Permite guardar un chunk y calcular su vector después, si el
embedding falla o pasa a hacerse en segundo plano. Hoy no se usa así, porque chunk y
vector se insertan juntos en la misma transacción, pero deja abierta la ingesta
asíncrona. `/search` ignora los chunks sin vector.

**(c) `cosine_distance` y no L2 ni inner product.** Los embeddings de OpenAI salen
normalizados (norma 1), así que los tres ordenan igual. Se elige coseno porque es la
convención habitual en RAG, su valor es fácil de leer (0 = misma dirección) y sobre todo
para que el índice HNSW con `vector_cosine_ops` que se añadirá después use el mismo
operador (`<=>`): si query e índice no coinciden, Postgres ignora el índice sin avisar.

**(d) Sin índice vectorial todavía.** A propósito. Con el corpus del programa (60 chunks)
un sequential scan tarda milisegundos, y es la línea base contra la que medir lo que
aporta HNSW o IVFFlat. Un índice aproximado además cambia resultados (recall < 100 %), y
eso hay que medirlo, no suponerlo.

## Búsqueda híbrida y reranking (sesión 10)

`POST /search` tiene dos interruptores, que dan las cuatro configuraciones del ejercicio:

| Config | `mode` | `rerank` | Qué hace |
|---|---|---|---|
| A | `vector` | `false` | Top-k por distancia coseno (lo de la sesión 8). |
| B | `hybrid` | `false` | Ranking vectorial y ranking full-text, fusionados con RRF; top-k. |
| C | `vector` | `true` | Top-50 por distancia; el cross-encoder se queda con el top-k. |
| D | `hybrid` | `true` | Top-50 de la fusión; el cross-encoder se queda con el top-k. |

**Rama léxica.** La migración `0002` añade a `chunks` una columna generada
`content_tsv = to_tsvector('english', content)` con índice GIN. Postgres la rellena y la
mantiene sola, así que la ingesta no cambia.

El enunciado da por hecho que los presupuestos están en español, pero el corpus de este repo
(el `budgets_sample.json` del programa) está en inglés. Por eso la configuración es
`english`: con `spanish`, palabras como *authentication* se reducirían mal y la rama léxica
fallaría también con consultas en inglés.

La consulta pasa por `plainto_tsquery`, con los términos combinados con OR. Con AND, una
descripción de proyecto casi nunca encuentra nada, porque ningún chunk contiene todos sus
términos. Los resultados se ordenan por `ts_rank_cd`.

**Fusión RRF.** `score = Σ 1/(k + rank)`, con el rank empezando en 1. Solo usa posiciones,
así que no hay que normalizar escalas distintas (distancia coseno frente a `ts_rank_cd`).
La constante de suavizado `k` se configura con `RRF_K` (por defecto 60, el valor del
paper original).

**Reranker.** Es el wrapper de cross-encoder del curso
(`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, multilingüe), adaptado en
[`reranker.py`](app/embedding_pipeline/reranker.py). Sigue el patrón recall-then-rerank:
se recuperan `RECALL_K` candidatos (50 por defecto) y el modelo se queda con los `k`
mejores. Se activa sin tocar código: con `RERANK_ENABLED=true` en el entorno, o con
`rerank` en cada petición.

El modelo trae torch, así que va en un grupo de dependencias opcional y el CI no lo
instala. Si falta, `/search` con `rerank: true` responde 503 indicando cómo instalarlo.

```bash
uv sync --group dev --group rerank                      # sentence-transformers + torch
uv run python -m app.embedding_pipeline.verify_reranker # descarga y prueba el modelo
uv run alembic upgrade head                             # 0002: columna tsvector + GIN
uv run python -m evals.retrieval.run                    # golden set → evals/retrieval/results.md
```

### Golden set y medición

[`evals/retrieval/golden_set.json`](evals/retrieval/golden_set.json) tiene 5
descripciones de proyecto, cada una con los presupuestos realmente útiles como referencia
anotados a mano. Dos están en español, como las reuniones reales con clientes.

Un chunk cuenta como relevante si su presupuesto lo es. Q4 solo tiene un presupuesto
relevante, con 4 chunks, así que su P@5 máxima es 0,8 y el techo de la media es 0,96.

La latencia mide solo la recuperación (`retrieve()`): la mediana de 5 ejecuciones tras un
calentamiento, sin contar la carga del modelo. El embedding de la consulta es común a las
cuatro configuraciones (unos 250 ms). Detalle por consulta en
[`evals/retrieval/results.md`](evals/retrieval/results.md).

| Config | Búsqueda | Reranking | P@5 media | Q1 | Q2 | Q3 | Q4 | Q5 | Latencia media (ms) |
|---|---|---|---|---|---|---|---|---|---|
| A | Vectorial | No | **0,88** | 0,6 | 1,0 | 1,0 | 0,8 | 1,0 | 4,0 |
| B | Híbrida | No | **0,68** | 0,6 | 0,8 | 1,0 | 0,0 | 1,0 | 5,9 |
| C | Vectorial | Sí | **0,84** | 0,6 | 0,8 | 1,0 | 0,8 | 1,0 | 566,9 |
| D | Híbrida | Sí | **0,84** | 0,6 | 0,8 | 1,0 | 0,8 | 1,0 | 570,3 |

**Qué se ve:**

- **La híbrida hunde Q4 (en español, de 0,8 a 0,0).** Con la configuración `english`, la
  consulta en español solo encuentra coincidencias espurias: «de» en *De-identification*,
  «control», y «informe», que al quitarle la terminación queda en *inform* y casa con
  *information*. A eso se suma que, con `RECALL_K=50` sobre un corpus de 60 chunks, la
  rama vectorial devuelve casi todo. Así, cada coincidencia espuria suma puntos de las dos
  ramas y adelanta a los chunks buenos, que solo aparecen en la vectorial.
- **En inglés, la híbrida empata o pierde poco.** Q2 baja de 1,0 a 0,8 porque cambia el
  *Merchant dashboard* de BUD-2024-003 por la migración del core bancario. Q3 y Q5 no
  cambian.
- **El reranker no mejora ni a la vectorial ni a la híbrida.** Solo arregla el desastre
  de la híbrida en Q4, porque reordena los 50 candidatos por su cuenta. Mete errores
  nuevos: un portal de reventa de moda en Q1 y la migración del core bancario en Q2.
  Cuesta unos 565 ms por consulta en CPU (50 pares), unas 140 veces lo que tarda la
  búsqueda vectorial.
- **Q1 se queda en 0,6 en todas las configuraciones.** El presupuesto que mejor encaja
  con la tienda online es BUD-2024-017, un MVP de e-commerce de 160 h. Sus componentes
  están descritos con una sola línea («Pay with card», «Send receipt»), con tan poco texto
  que el buscador apenas los ve parecidos a la consulta: solo entran uno o dos de sus seis
  chunks. Es un límite de los datos, y ni la búsqueda híbrida ni el reranker lo corrigen.

### Conclusiones

Para el proyecto usaría hoy la configuración **A (vectorial, sin reranking)**:
- **Es la más precisa.** Saca 0,88 sobre un techo de 0,96.
- **Es la más rápida.** Tarda unos 4 ms.
- **La híbrida no aporta.** Solo tendría sentido cuando consulta y corpus compartan idioma.
  Con transcripciones en español y presupuestos en inglés, la rama léxica mete ruido.
  Habría que traducir antes la consulta al inglés técnico del corpus, o indexar el corpus
  en el idioma de las consultas.
- **El reranker no justifica su latencia en este caso.** Medio segundo es poco al lado de
  los varios segundos que tarda el LLM en generar la estimación, así que el coste sería
  aceptable. El problema es que no aporta nada: con 60 chunks y presupuestos bien separados
  por sector, el bi-encoder ya acierta casi siempre, y el cross-encoder genérico (entrenado
  en MS MARCO, preguntas web) no entiende mejor que él qué presupuesto sirve para estimar.

Lo volvería a medir si el corpus crece a cientos de presupuestos, donde el top-50
vectorial empieza a dejar fuera cosas y el reranking tiene margen, y con un golden set
mayor. Con 5 consultas, una diferencia de 0,04 es un solo chunk.

## Pruebas

Ejecuta las pruebas localmente, sin llamar a OpenAI ni a Anthropic:

```bash
uv run pytest
```

- `tests/test_sessions_api.py` (`httpx.AsyncClient`): el flujo completo de sesiones.
  La memoria se actualiza y se reinyecta entre dos peticiones, un PDF adjunto cambia
  la salida, y tras 8 turnos el historial enviado al LLM nunca pasa de la ventana
  (tamaño exacto, roles alternos y se descarta el par más antiguo).
- `tests/test_sessions.py`: ventana deslizante, fusión y saneado de `ProjectMetadata`,
  expulsión de sesiones.
- `tests/test_attachments.py`: extracción con PDFs y DOCX reales generados en el test,
  formatos no soportados, ficheros falsos, PDF sin texto y límites.
- `tests/prompts/`: templates de estimación (v1, v2), de sesión y del extractor, sin
  red y en milisegundos.
- `tests/test_api.py`: contrato de `/estimate`, que no ha cambiado.
- `tests/test_providers_chat.py`: `process_chat` y que el payload de una sola
  petición no cambia respecto a antes.
- `tests/test_streamlit_app.py`: el cliente con `AppTest` y el HTTP simulado.
- `tests/test_turn_observed.py`: el evento `turn_observed`, los totales por turno y el
  snapshot `GET /sessions/{id}`.
- `tests/test_stress_*.py`: métricas, escenarios, PDFs, runner (con un LLM simulado) y
  generador de tablas del stress test.
- `tests/test_streaming.py`: streaming de los proveedores con el SDK simulado.
- `tests/embedding_pipeline/`: chunker (formato del texto, metadata, tokens), embedder
  (batches de 100, orden de los vectores, reintentos 1-2-4 s, límite de tokens, logs),
  validación de los contratos (422/503) y el corpus del programa.
  `test_ingest_and_search.py` va contra un Postgres real (BD `estimator_test`, que crea
  si falta; `TEST_DATABASE_URL` la cambia) con un embedder determinista: ingesta y
  chunks persistidos, 409 con el `document_id` existente, rollback sin documentos
  huérfanos si falla el embedder, orden por distancia coseno y chunks sin embedding. Si
  Postgres no está levantado (`docker compose up -d postgres`), esos tests se saltan.
  `test_hybrid_and_rerank.py`, también contra Postgres real:
  - la híbrida encuentra por palabra clave lo que los vectores no distinguen;
  - `vector` sigue siendo el modo por defecto;
  - el reranker recibe todo el pool de recall y se queda con el top-k;
  - `RERANK_ENABLED` manda si la petición no dice nada;
  - 503 si falta el grupo `rerank`.

  El reranker es un doble, así que no hace falta torch. `test_fusion.py` comprueba la
  fórmula de RRF y los desempates.
- `tests/test_query_examples.py`: las cinco queries y el formato de la salida.

Ningún test llama al LLM ni a la API de embeddings: usan un doble que distingue la llamada de estimación de la
del extractor. Por eso no pueden demostrar que el modelo real mantiene la coherencia
entre turnos; eso solo se ve con una conversación real.

GitHub Actions ejecuta estas pruebas automáticamente en cada push y pull
request.
