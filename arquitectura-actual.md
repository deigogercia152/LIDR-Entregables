# Diagnóstico arquitectónico — Sesión 09 (pre-work)

Estado del servicio IA de `estimador-cag/` al cierre de la Sesión 08 (rama `session-08/pre-exercise`),
qué hace hoy con una transcripción cruda y qué le falta para llegar a una estimación fundamentada.

**Nota sobre los nombres de módulos.** El enunciado habla de `ingest/`, `embedding_pipeline/` y
`storage/`. En este repo existen así:
- **ingest:** `app/attachments.py`, que extrae texto de PDF/DOCX/TXT (S06), y
  `scripts/ingest_corpus.py`, que carga el corpus.
- **embedding_pipeline:** `app/embedding_pipeline/`, con el chunker, el embedder y el router.
- **storage:** `app/db.py` + `app/embedding_pipeline/models.py` + `alembic/`, sobre Postgres 16 con
  pgvector.

---

## 1. Diagrama de la arquitectura actual

```mermaid
flowchart LR
  subgraph FE["Frontend"]
    ST["Streamlit<br/>streamlit_app.py"]
  end

  subgraph BE["Backend de negocio"]
    NOBE["No existe: Streamlit<br/>llama directo al servicio IA"]
  end

  subgraph AI["Servicio IA — FastAPI (estimador-cag/app)"]
    subgraph EST["Estimación CAG (S02–S06)"]
      R1["POST /api/v1/sessions<br/>POST /api/v1/sessions/{id}/estimate<br/>GET /api/v1/sessions/{id}"]
      R2["POST /api/v1/estimate<br/>reference_projects: los escribe<br/>el cliente a mano"]
      HL["GET /health"]
      ATT["ingest de adjuntos<br/>attachments.py · PDF/DOCX/TXT → texto"]
      TURN["session_service.run_turn<br/>SessionStore en memoria"]
      PR["prompts/ · Jinja v1/v2<br/>few-shot estáticos"]
      LLM["llm_services + providers<br/>OpenAI · Anthropic"]
    end
    subgraph EMB["embedding_pipeline/ + storage (S07–S08)"]
      ING["POST /embeddings/ingest"]
      CH["chunker.py<br/>1 chunk = 1 componente"]
      EB["embedder.py<br/>text-embedding-3-small · 1536"]
      SR["POST /search<br/>query ≤ 2000 chars, k"]
      DB[("storage · db.py, models.py, alembic<br/>Postgres 16 + pgvector<br/>17 documents · 60 chunks")]
    end
  end

  ST -- "transcript + parámetros + adjuntos" --> R1
  R1 --> ATT --> TURN --> PR --> LLM
  R2 --> PR
  LLM -- "texto de estimación + project_metadata" --> ST
  SCR["scripts/ingest_corpus.py<br/>data/budgets_sample.json"] -- "1 presupuesto JSON" --> ING
  ING --> CH --> EB --> DB
  QE["query_examples.py · scripts/trace_s09.py"] -- "query" --> SR
  SR --> EB
  SR -- "cosine_distance + top-k" --> DB
  SR -- "chunks + distance" --> QE
  SR -.- STOP["FIN DE LO IMPLEMENTADO<br/>/search devuelve chunks a un script,<br/>ni Streamlit ni /estimate los usan"]

  classDef missing fill:#eeeeee,stroke:#999999,stroke-dasharray: 5 5,color:#555555
  classDef stop fill:#ffe0e0,stroke:#cc0000,color:#990000
  class NOBE missing
  class STOP stop
```

**Cómo leerlo:**
- **Hay dos flujos que no se tocan.**
  - El de estimación (Streamlit → sesiones → prompt → LLM) no consulta la base vectorial.
  - El de embeddings (ingest → chunker → embedder → pgvector → `/search`) acaba devolviendo chunks a
    un script de terminal.
- **Dónde se corta el flujo con una transcripción.** Si llega una transcripción, solo puede ir por el
  primer flujo. Por el segundo no entra: `/search` la rechaza por longitud (paso 2a).

---

## 2. Trace anotado de `02_ambiguous.txt`

**Cómo reproducirlo:** desde `estimador-cag/`, con el stack y el corpus de la S08 cargados.

```bash
docker compose up -d                                            # postgres + ai_service
docker compose run --rm ai_service alembic upgrade head          # solo la primera vez
docker compose run --rm ai_service python scripts/ingest_corpus.py   # 17 presupuestos; 409 si ya están
uv run python -m scripts.trace_s09 examples/transcripts/02_ambiguous.txt
```

**Qué es [`scripts/trace_s09.py`](estimador-cag/scripts/trace_s09.py):** un script de cliente que no
cambia el servicio.
- **Paso 1:** embebe la transcripción con el embedder del propio servicio.
- **Paso 2a:** llama a `POST /search` con la transcripción completa.
- **Paso 2b:** llama a `POST /search` con la transcripción recortada a 2000 caracteres.
- **Paso 2c:** ordena los 60 chunks con el vector del paso 1, usando la misma expresión
  `cosine_distance` que `/search`.

**Coste:** dos llamadas a OpenAI, la del paso 1 y la del 2b. Necesita `OPENAI_API_KEY`, en
`estimador-cag/.env` o exportada en la shell. Sin ella, el script falla en el paso 1.

**Salida:** la salida completa, sin recortes, está en
[`estimador-cag/examples/trace_s09_output.txt`](estimador-cag/examples/trace_s09_output.txt). Abajo
solo se recortan los campos que repiten la transcripción entera.

### Paso 1 — Embeber la transcripción completa

```text
=== Step 1: embed the full transcript (app.embedding_pipeline.embedder) ===
2026-12-08 13:26:43 [info     ] embedding_batch                chunks=1 latency_ms=2190 model=text-embedding-3-small tokens=890
chars=2854 tokens=890 model=text-embedding-3-small
dimension=1536 l2_norm=0.999691
first=0.006233 last=0.019012
```

**Qué representa el vector:**
- **Un solo punto para toda la conversación.** Es un vector de 1536 dimensiones con norma 1 (OpenAI
  devuelve los vectores normalizados, así que la distancia coseno equivale a 1 − producto escalar).
  Resume en ese punto una conversación de 890 tokens que mezcla cinco necesidades:
  - tienda online;
  - puntos o club de fidelización;
  - panel con pedidos y stock;
  - pago con tarjeta;
  - email de confirmación.
- **Con mucho ruido alrededor.** La conversación incluye además bastante charla: la tienda del padre,
  la sobrina, el primo de Francia, el cuaderno.
- **Las componentes sueltas no dicen nada.** La primera (0,0062) y la última (0,0190) no tienen
  significado por sí solas. Lo único interpretable es la posición del punto frente a los chunks del
  corpus, y esos chunks rondan los 100 tokens cada uno, en inglés técnico.

### Paso 2 — Búsqueda semántica (top-5)

**2a. `POST /search` con la transcripción completa:**

```text
HTTP 422
{
  "detail": [
    {
      "type": "string_too_long",
      "loc": ["body", "query"],
      "msg": "String should have at most 2000 characters",
      "input": "Reunión exploratoria — sin título claro todavía\nCliente: Rubén Castaño (gerente, Casa Castaño — tienda de productos gourmet)\n… [los 2854 caracteres de la transcripción, devueltos íntegros] …",
      "ctx": { "max_length": 2000 }
    }
  ]
}
```

> La búsqueda semántica tal como la diseñé en la S08 (`SearchRequest.query` con `max_length=2000`)
> no acepta una transcripción de reunión. Además, el error devuelve la transcripción entera en
> `input`, incluido el nombre del cliente.

**2b. `POST /search` con los primeros 2000 caracteres.** El texto se corta en
`[00:03:40] … ¿Tenéis volumen previsto,`, así que se pierden el email de confirmación, la mención a
Francia y la petición de «decidme un número».

```text
HTTP 200
{
  "query": "Reunión exploratoria — sin título claro todavía\n… [primeros 2000 caracteres] …¿Tenéis volumen previsto,",
  "k": 5,
  "search_time_ms": 747,
  "results": [
    {
      "chunk_id": 17, "document_id": 5, "chunk_type": "budget_component",
      "content": "[Project: Headless e-commerce storefront with personalized recommendations]\n[Client sector: ecommerce | Year: 2024 | Main tech: node]\n\nComponent: Cart and checkout service\nDescription: Stateless cart service with promotion engine, tax calculation and a checkout orchestration that integrates the payment provider.\nTech stack: node, redis, postgresql\nComplexity: high\nEstimated hours: 140",
      "distance": 0.5972957809425798,
      "metadata": {"year": 2024, "chunk_id": "BUD-2024-005::CART-002", "budget_id": "BUD-2024-005", "complexity": "high", "component_id": "CART-002", "client_sector": "ecommerce", "estimated_hours": 140.0, "main_technology": "node"}
    },
    {
      "chunk_id": 16, "document_id": 5, "chunk_type": "budget_component",
      "content": "[Project: Headless e-commerce storefront with personalized recommendations]\n[Client sector: ecommerce | Year: 2024 | Main tech: node]\n\nComponent: Product catalog API\nDescription: GraphQL catalog API with faceted search, inventory availability and multi-currency pricing backed by Elasticsearch.\nTech stack: node, graphql, elasticsearch\nComplexity: medium\nEstimated hours: 150",
      "distance": 0.6053513594640545,
      "metadata": {"year": 2024, "chunk_id": "BUD-2024-005::CATALOG-001", "budget_id": "BUD-2024-005", "complexity": "medium", "component_id": "CATALOG-001", "client_sector": "ecommerce", "estimated_hours": 150.0, "main_technology": "node"}
    },
    {
      "chunk_id": 19, "document_id": 5, "chunk_type": "budget_component",
      "content": "[Project: Headless e-commerce storefront with personalized recommendations]\n[Client sector: ecommerce | Year: 2024 | Main tech: node]\n\nComponent: Storefront PWA\nDescription: Progressive web app storefront consuming the headless APIs with server-side rendering for SEO.\nTech stack: next_js, react\nComplexity: low\nEstimated hours: 60",
      "distance": 0.6316735708073892,
      "metadata": {"year": 2024, "chunk_id": "BUD-2024-005::STORE-004", "budget_id": "BUD-2024-005", "complexity": "low", "component_id": "STORE-004", "client_sector": "ecommerce", "estimated_hours": 60.0, "main_technology": "node"}
    },
    {
      "chunk_id": 18, "document_id": 5, "chunk_type": "budget_component",
      "content": "[Project: Headless e-commerce storefront with personalized recommendations]\n[Client sector: ecommerce | Year: 2024 | Main tech: node]\n\nComponent: Personalized recommendations\nDescription: Collaborative-filtering recommendations served from a feature store and exposed as a low-latency API for product and cart pages.\nTech stack: node, redis\nComplexity: medium\nEstimated hours: 110",
      "distance": 0.6317693947248308,
      "metadata": {"year": 2024, "chunk_id": "BUD-2024-005::RECO-003", "budget_id": "BUD-2024-005", "complexity": "medium", "component_id": "RECO-003", "client_sector": "ecommerce", "estimated_hours": 110.0, "main_technology": "node"}
    },
    {
      "chunk_id": 26, "document_id": 7, "chunk_type": "budget_component",
      "content": "[Project: Grocery delivery app with slot booking and route optimization]\n[Client sector: ecommerce | Year: 2024 | Main tech: go]\n\nComponent: Real-time inventory sync\nDescription: Near-real-time inventory synchronization from store systems with out-of-stock substitution suggestions.\nTech stack: go, kafka\nComplexity: medium\nEstimated hours: 120",
      "distance": 0.6399156896627434,
      "metadata": {"year": 2024, "chunk_id": "BUD-2024-007::INV-003", "budget_id": "BUD-2024-007", "complexity": "medium", "component_id": "INV-003", "client_sector": "ecommerce", "estimated_hours": 120.0, "main_technology": "go"}
    }
  ]
}
```

**2c. El vector del paso 1 (transcripción completa) contra pgvector**, con la misma consulta que
`/search`:

```text
1. chunk_id=16 distance=0.6083 [BUD-2024-005::CATALOG-001] sector=ecommerce
2. chunk_id=17 distance=0.6138 [BUD-2024-005::CART-002] sector=ecommerce
3. chunk_id=18 distance=0.6372 [BUD-2024-005::RECO-003] sector=ecommerce
4. chunk_id=19 distance=0.6388 [BUD-2024-005::STORE-004] sector=ecommerce
5. chunk_id=27 distance=0.6444 [BUD-2024-008::RET-001] sector=ecommerce
all 60 chunks: min=0.6083 median=0.7026 max=0.7752
```

> **Referencia de la S08 (`estimador-cag/output_examples.txt`):** una query directa en inglés
> («REST API development with JWT authentication…») sacó un top-1 de **0,41**. Una query de un
> dominio que no está en el corpus («mobile application for restaurant reservations») sacó un top-1
> de **0,57**. La transcripción, con contenido que sí está en el corpus, se queda en **0,60–0,61**.

### Paso 3 — Lectura de los chunks devueltos

Los cinco resultados de `/search` (2b) son del sector ecommerce. A nivel de tema, el resultado es
correcto: Rubén quiere vender por internet. A nivel de qué presupuesto usar como referencia, no lo es.

| # | Presupuesto (sector) | Chunk | ¿Relevante para Rubén? |
|---|---|---|---|
| 1 | BUD-2024-005 · headless e-commerce (ecommerce) | Cart and checkout, 140 h | **Sí en el qué, no en el tamaño.** Cubre carrito y pago, que es lo que pide en `[00:03:01]`. Pero incluye motor de promociones, cálculo de impuestos y Redis, una escala que una tienda gourmet que lleva el stock en un cuaderno no necesita. |
| 2 | BUD-2024-005 (ecommerce) | Product catalog API, 150 h | **A medias.** Hace falta un catálogo, pero no GraphQL con Elasticsearch ni búsqueda facetada. El multi-moneda solo encajaría si se cumple lo de Francia «más adelante». |
| 3 | BUD-2024-005 (ecommerce) | Storefront PWA, 60 h | **Sí.** Es «que la gente entre, vea los productos y compre». |
| 4 | BUD-2024-005 (ecommerce) | Personalized recommendations, 110 h | **No.** Rubén pide fidelizar con puntos o un club, no recomendaciones por filtrado colaborativo. Parece que «fidelizar / cliente que repite» se ha acercado a «recommendations». Es un falso positivo que inflaría la estimación en 110 h. |
| 5 | BUD-2024-007 · grocery delivery (ecommerce) | Real-time inventory sync, 120 h | **Poco.** Rubén quiere ver el stock en un panel, no sincronizar inventario en tiempo real con Kafka entre tiendas. |

**En la variante 2c (transcripción completa, sin recortar):**
- **Mismo presupuesto dominante.** Las cuatro primeras posiciones siguen siendo de BUD-2024-005.
- **El quinto cambia, a peor.** El quinto pasa a ser un portal de devoluciones de moda
  (BUD-2024-008::RET-001), que no tiene nada que ver con lo que pide Rubén.

**Lo que no ha salido, y debería:**
- **BUD-2024-017 (Bare-bones e-commerce MVP, 160 h en total):** login, lista de productos, carrito,
  checkout «Pay with card», «Order email» y página de administración. Es casi exactamente el alcance
  de Rubén, sin la fidelización y con un panel más simple, y ninguno de sus seis chunks entra en el
  top-5 de ninguna de las dos variantes.
- **El «Merchant dashboard» de BUD-2024-003,** que sería la referencia para el panel de control.
- **Fidelización:** no hay ningún presupuesto en el corpus (cero coincidencias de «loyalty» o
  «reward» en `budgets_sample.json`), y el sistema no lo avisa.

**Veredicto honesto:**
- **El sector sale bien; la referencia, no.** El sistema acierta el sector, pero toma como referencia
  un proyecto de 460 h cuando el más parecido es uno de 160 h.
- **Una de cinco necesidades cubierta.** De las cinco necesidades de la reunión, solo «tienda con
  carrito y pago» tiene buenas referencias en el top-5.

---

## 3. Diagnóstico: cinco fallos identificados

### Fallo 1 — La transcripción no cabe en la búsqueda y recortarla pierde requisitos
- **Problema observado:** `POST /search` responde 422 con la transcripción completa (2854 caracteres
  frente a un máximo de 2000, paso 2a). Recortada (paso 2b), se pierde todo lo que va después de
  `[00:03:40]`: el email de confirmación, Francia y la petición de precio.
- **Causa probable:** `/search` se diseñó en la S08 para queries cortas escritas a mano. Entre la
  transcripción cruda y el retriever no hay ninguna pieza que construya la consulta.
- **Propuesta de solución:** una etapa que convierta la transcripción en consultas de búsqueda antes
  de recuperar nada. Subir el límite de caracteres no lo arregla: solo traslada el problema a los
  fallos 2 y 3.

### Fallo 2 — Una sola consulta para cinco necesidades: un presupuesto acapara el top-5
- **Problema observado:** 4 de los 5 resultados son de BUD-2024-005, tanto en 2b como en 2c. El
  panel, el email y la fidelización no tienen ningún chunk entre los resultados.
- **Causa probable:** toda la reunión se embebe en un único vector, cuyo tema dominante es la tienda
  online, mientras que el corpus está troceado por componente. Lo más parecido a esa media son los
  componentes de un mismo proyecto de e-commerce.
- **Propuesta de solución:** descomponer la reunión en una necesidad por consulta, recuperar por
  separado para cada una y combinar los resultados limitando cuántos chunks puede aportar un mismo
  presupuesto.

### Fallo 3 — Las distancias no distinguen relevante de irrelevante
- **Problema observado:** los 60 chunks del corpus quedan entre 0,608 y 0,775 (mediana 0,703), y el
  top-5 cabe en 0,036 (paso 2c). El mejor resultado (0,597) está más lejos que el de una query sin
  ningún presupuesto parecido en el corpus (0,569, S08).
- **Causa probable:** la consulta es una conversación coloquial en español, con relleno, y se compara
  con descripciones técnicas en inglés de unos 100 tokens. El idioma y el registro alejan todos los
  chunks por igual.
- **Propuesta de solución:** normalizar las consultas al idioma y registro del corpus (frases técnicas
  cortas en inglés) antes de embeber, y calibrar un umbral de distancia con esas consultas
  normalizadas.

### Fallo 4 — El presupuesto con el alcance más parecido no aparece
- **Problema observado:** BUD-2024-017 (MVP de 160 h con checkout con tarjeta, email de pedido y
  administración) no entra en ningún top-5. Entra BUD-2024-005, que suma 460 h. No he generado
  ninguna estimación. Por la proporción entre 460 h y 160 h, una estimación basada en esa
  referencia saldría anclada en torno a tres veces por encima.
- **Causa probable:** los chunks de BUD-2024-017 son tickets de una línea («Pay with card», «Send
  receipt»), con muy poco texto que pueda coincidir semánticamente. Además, ni el chunk ni el
  ranking llevan una señal de escala que permita preferir un proyecto pequeño para un cliente
  pequeño.
- **Propuesta de solución:** un chunk adicional por presupuesto completo (resumen, lista de
  componentes y horas totales) para poder encontrar proyectos parecidos en conjunto, y señales de
  escala del cliente que sirvan para preferir presupuestos de tamaño comparable.

### Fallo 5 — Lo recuperado nunca llega a la estimación
- **Problema observado:** el top-5 del paso 2b termina en la salida estándar de
  `scripts/trace_s09.py`. El propio trace tuvo que ser un script de cliente aparte porque ningún
  endpoint encadena búsqueda y estimación.
  - **Por `/api/v1/estimate`:** llevar esos chunks a una estimación obligaría a copiarlos a mano en
    `reference_projects`.
  - **Por el flujo de Streamlit** (`POST /api/v1/sessions/{id}/estimate`): no hay ningún hueco para
    ellos en el prompt.

  Hoy la estimación de Rubén saldría solo de los ejemplos few-shot estáticos del prompt, no de los
  17 presupuestos históricos.
- **Causa probable:** no existe ninguna pieza que orqueste la secuencia transcripción → búsqueda →
  contexto dentro del servicio. La S07 y la S08 construyeron el almacén, pero no lo conectaron con
  la estimación.
- **Propuesta de solución:** un orquestador dentro del servicio IA que, en cada turno de estimación,
  llame al retriever y meta en el prompt de sesión los presupuestos seleccionados, con sus horas y
  con lo que no tiene referencia.

### Otros
- **Falso positivo sin aviso de hueco.** No hay umbral ni informe de cobertura: el corpus no tiene
  fidelización, pero `/search` devuelve «Personalized recommendations» como si lo fuera. El fallo 3
  hace que hoy ese umbral sea imposible de fijar.
- **El 422 devuelve el texto del cliente.** El error de validación devuelve la transcripción completa
  en `input`, incluido el nombre del cliente. Si ese cuerpo de error llega a algún log, es una fuga
  de PII.
- **Sin backend de negocio, sesiones en memoria.** Streamlit habla directo con el servicio IA y las
  sesiones viven en memoria (`SessionStore`): un reinicio las borra.

---

## 4. Propuesta de evolución arquitectónica

```mermaid
flowchart LR
  subgraph FE["Frontend"]
    ST["Streamlit<br/>streamlit_app.py"]
  end

  subgraph BE["Backend de negocio"]
    NOBE["Sigue sin existir<br/>fuera de esta propuesta"]
  end

  subgraph AI["Servicio IA — FastAPI"]
    R1["POST /api/v1/sessions/{id}/estimate"]
    ORCH["NUEVO · Orquestador del turno<br/>transcripción → referencias → prompt"]
    REQ["NUEVO · Extractor de necesidades<br/>reunión → N frases técnicas en inglés<br/>+ señales de escala del cliente"]
    RET["NUEVO · Retriever por necesidad<br/>1 búsqueda por necesidad, umbral,<br/>máx. chunks por presupuesto,<br/>informe de cobertura"]
    CTX["NUEVO · Constructor de contexto<br/>agrupa por presupuesto, horas,<br/>marca necesidades sin referencia"]
    TURN["session_service.run_turn<br/>MODIFICADO: prompt con referencias"]
    LLM["llm_services + providers"]
    EB["embedder.py"]
    CH["chunker.py<br/>MODIFICADO: + chunk de proyecto"]
    ING["POST /embeddings/ingest"]
    DB[("Postgres + pgvector<br/>chunks de componente<br/>+ NUEVO chunk de proyecto")]
    SR["POST /search<br/>sin cambios: depuración"]
  end

  ST -- "transcript + parámetros" --> R1 --> ORCH
  ORCH -- "transcripción completa" --> REQ
  REQ -- "necesidades + escala" --> RET
  RET -- "vectores de cada necesidad" --> EB
  RET -- "top-k por necesidad" --> DB
  RET -- "chunks + distancia + cobertura" --> CTX
  CTX -- "bloque de referencias" --> TURN --> LLM
  LLM -- "estimación + project_metadata" --> ST
  ING --> CH --> EB --> DB
  SR --> DB

  classDef new fill:#fff1c2,stroke:#d48a00,stroke-width:2px,color:#5c3b00
  classDef changed fill:#e3f0ff,stroke:#2f6fb3,stroke-dasharray: 4 3,color:#173a63
  classDef missing fill:#eeeeee,stroke:#999999,stroke-dasharray: 5 5,color:#555555
  class ORCH,REQ,RET,CTX new
  class TURN,CH,DB changed
  class NOBE missing
```

Leyenda: **amarillo = nuevo**, **azul discontinuo = modificado**, gris = no existe. El resto ya
estaba en la sección 1. Para que el diagrama se lea mejor, faltan cajas que siguen igual:
- `attachments.py`
- `prompts/`
- `POST /api/v1/estimate`
- `GET /api/v1/sessions/{id}`
- `GET /health`
- `scripts/ingest_corpus.py`
- `query_examples.py`

| Fallo | Pieza que lo ataca |
|---|---|
| 1 · no cabe y se recorta | Extractor de necesidades: la transcripción nunca va entera al embedder |
| 2 · un presupuesto acapara | Extractor (una consulta por necesidad) + retriever (tope de chunks por presupuesto) |
| 3 · distancias comprimidas | Extractor (inglés técnico, como el corpus) + umbral en el retriever |
| 4 · falta el MVP de 160 h | Chunk de proyecto en la ingesta + señales de escala |
| 5 · no llega a la estimación | Orquestador + constructor de contexto + prompt de sesión con referencias |

El **extractor** convierte la reunión en necesidades en inglés técnico más señales de escala; el
**retriever** busca cada necesidad por separado, descarta lo que queda más allá del umbral y dice qué
necesidades no tienen referencia; el **constructor de contexto** agrupa los chunks por presupuesto con
sus horas y añade esos huecos; el **orquestador** encadena las tres piezas dentro del turno de sesión
que ya existe. Fluye: texto → lista de necesidades → chunks con distancia y cobertura → bloque de
referencias en el prompt. **La pieza más crítica es el extractor de necesidades**: ataca tres de los
cinco fallos y su efecto se mide repitiendo este trace. Conectar primero el retriever actual a la
estimación (fallo 5) anclaría a Rubén a un proyecto de 460 h y a un falso positivo de
recomendaciones: más contexto, pero erróneo, y eso es peor que ninguno.
