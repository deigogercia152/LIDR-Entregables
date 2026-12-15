# Resultados del golden set (generado por `evals/retrieval/run.py`)

P@5 = chunks de un presupuesto relevante entre los 5 primeros / 5. Latencia = mediana de 5 ejecuciones de `retrieve()` por consulta, tras un calentamiento.
`recall_k=50`, `rrf_k=60`, reranker `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`.

| Config | Búsqueda | Reranking | P@5 media | Q1 | Q2 | Q3 | Q4 | Q5 | Latencia media (ms) | Latencia máx. (ms) |
|---|---|---|---|---|---|---|---|---|---|---|
| A | Vectorial | No | **0.88** | 0.6 | 1.0 | 1.0 | 0.8 | 1.0 | 4.0 | 4.6 |
| B | Híbrida | No | **0.68** | 0.6 | 0.8 | 1.0 | 0.0 | 1.0 | 5.9 | 6.4 |
| C | Vectorial | Sí | **0.84** | 0.6 | 0.8 | 1.0 | 0.8 | 1.0 | 566.9 | 648.5 |
| D | Híbrida | Sí | **0.84** | 0.6 | 0.8 | 1.0 | 0.8 | 1.0 | 570.3 | 656.4 |

Embedding de la consulta (común a las cuatro, una llamada a OpenAI): media 251 ms.

## Top-5 por consulta (✓ = presupuesto relevante)

**Q1** (es) — Tienda online para una tienda gourmet: catálogo de productos, carrito, pago con tarjeta, email de confirmación del pedido y un panel de administración para gestionar productos y stock.

- A: BUD-2024-005::CART-002 ✓, BUD-2024-005::CATALOG-001 ✓, BUD-2024-007::INV-003, BUD-2024-007::SLOT-001, BUD-2024-017::MVP-006 ✓
- B: BUD-2024-007::INV-003, BUD-2024-017::MVP-005 ✓, BUD-2024-017::MVP-001 ✓, BUD-2024-001::NOTIF-004, BUD-2024-005::CART-002 ✓
- C: BUD-2024-005::CATALOG-001 ✓, BUD-2024-005::CART-002 ✓, BUD-2024-008::RESALE-003, BUD-2024-007::SLOT-001, BUD-2024-017::MVP-005 ✓
- D: BUD-2024-005::CATALOG-001 ✓, BUD-2024-005::CART-002 ✓, BUD-2024-008::RESALE-003, BUD-2024-007::SLOT-001, BUD-2024-017::MVP-005 ✓

**Q2** (en) — Mobile banking app with OAuth 2.0 login, PSD2 account aggregation, a transaction ledger and push notifications for every payment.

- A: BUD-2024-001::NOTIF-004 ✓, BUD-2024-001::PSD2-002 ✓, BUD-2024-001::TXN-003 ✓, BUD-2024-001::AUTH-001 ✓, BUD-2024-003::DASH-004 ✓
- B: BUD-2024-001::NOTIF-004 ✓, BUD-2024-001::TXN-003 ✓, BUD-2024-001::PSD2-002 ✓, BUD-2024-001::AUTH-001 ✓, BUD-2024-016::MONO-001
- C: BUD-2024-001::TXN-003 ✓, BUD-2024-001::NOTIF-004 ✓, BUD-2024-001::PSD2-002 ✓, BUD-2024-001::AUTH-001 ✓, BUD-2024-016::MONO-001
- D: BUD-2024-001::TXN-003 ✓, BUD-2024-001::NOTIF-004 ✓, BUD-2024-001::PSD2-002 ✓, BUD-2024-001::AUTH-001 ✓, BUD-2024-016::MONO-001

**Q3** (en) — Remote patient monitoring: ingest readings from wearables, raise clinical alerts on abnormal values and give the care team a dashboard, integrated with the hospital FHIR records.

- A: BUD-2024-010::CARE-003 ✓, BUD-2024-010::ALERT-002 ✓, BUD-2024-010::INGEST-001 ✓, BUD-2024-009::FHIR-001 ✓, BUD-2024-009::VIDEO-003 ✓
- B: BUD-2024-010::CARE-003 ✓, BUD-2024-010::ALERT-002 ✓, BUD-2024-010::INGEST-001 ✓, BUD-2024-009::FHIR-001 ✓, BUD-2024-009::VIDEO-003 ✓
- C: BUD-2024-010::CARE-003 ✓, BUD-2024-010::ALERT-002 ✓, BUD-2024-010::INGEST-001 ✓, BUD-2024-009::FHIR-001 ✓, BUD-2024-009::CONSENT-004 ✓
- D: BUD-2024-010::CARE-003 ✓, BUD-2024-010::ALERT-002 ✓, BUD-2024-010::INGEST-001 ✓, BUD-2024-009::FHIR-001 ✓, BUD-2024-009::CONSENT-004 ✓

**Q4** (es) — Sistema de gestión de almacén con control de inventario, coordinación de robots móviles, planificación de muelles de carga y un informe de KPIs operativos.

- A: BUD-2024-014::KPI-004 ✓, BUD-2024-014::WMS-001 ✓, BUD-2024-014::YARD-003 ✓, BUD-2024-014::AGV-002 ✓, BUD-2024-011::STOCK-002
- B: BUD-2024-011::DISP-003, BUD-2024-016::MONO-001, BUD-2024-001::PSD2-002, BUD-2024-012::EDC-001, BUD-2024-012::ANON-002
- C: BUD-2024-014::KPI-004 ✓, BUD-2024-014::WMS-001 ✓, BUD-2024-014::YARD-003 ✓, BUD-2024-014::AGV-002 ✓, BUD-2024-011::DISP-003
- D: BUD-2024-014::KPI-004 ✓, BUD-2024-014::WMS-001 ✓, BUD-2024-014::YARD-003 ✓, BUD-2024-014::AGV-002 ✓, BUD-2024-011::DISP-003

**Q5** (en) — Factory IoT platform: sensor telemetry ingestion, predictive maintenance models, integration with the existing SCADA dashboards and energy consumption forecasting.

- A: BUD-2024-013::SCADA-003 ✓, BUD-2024-013::TELE-001 ✓, BUD-2024-013::PRED-002 ✓, BUD-2024-015::METER-001 ✓, BUD-2024-015::FORECAST-003 ✓
- B: BUD-2024-013::SCADA-003 ✓, BUD-2024-013::TELE-001 ✓, BUD-2024-013::PRED-002 ✓, BUD-2024-015::FORECAST-003 ✓, BUD-2024-015::METER-001 ✓
- C: BUD-2024-013::SCADA-003 ✓, BUD-2024-013::TELE-001 ✓, BUD-2024-013::PRED-002 ✓, BUD-2024-015::METER-001 ✓, BUD-2024-015::FORECAST-003 ✓
- D: BUD-2024-013::SCADA-003 ✓, BUD-2024-013::TELE-001 ✓, BUD-2024-013::PRED-002 ✓, BUD-2024-015::METER-001 ✓, BUD-2024-015::FORECAST-003 ✓
