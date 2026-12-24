# Blueprint Técnico Definitivo (v2.1) — `ResolveGuard` (`resolveguard-mcp`)

**Subtítulo:** *Bilingual E-Commerce Support Triage & Safe-Data MCP Platform*  
**Objetivo:** Conseguir entrevistas para **Junior AI Solutions / Automation Engineer** (Wizeline, IBM, Globant, startups remotas LatAm/EE. UU.) entre febrero y mayo 2027.  
**Ritmo:** 2–3 h/día · **Duración:** 6 semanas (6 Ene – 16 Feb 2027) · **Presupuesto:** \$0 USD/mes.

---

## 1. Problema de Negocio Real

Una operación de **E-Commerce B2B/B2C bilingüe (ES-MX / EN)** recibe tickets sobre **devoluciones, garantías, retrasos de envío, pedidos dañados y reembolsos** (incluyendo jerga mexicana real: *guía de rastreo, paquetería, CFDI, monedero vs. reembolso, Spanglish*).
* **Solución:** Plataforma auditable dirigida por una **máquina de estados explícita** en `FastAPI` que clasifica tickets, consulta datos de pedidos exclusivamente vía **`SafePG-MCP`** (aislamiento real por tenant y cliente en PostgreSQL), recupera políticas con **RAG híbrido + verificación determinística de citas + abstención**, y exige **aprobación humana (*Human-in-the-Loop*)** antes de ejecutar cualquier acción financiera o de riesgo.

---

## 2. Arquitectura Limpia (v2.1)

```mermaid
flowchart TD
    UI["Frontend 'Mission Control' (React + Vite + Tailwind en Vercel) — Replay + Live"] --> API["FastAPI Async (Máquina de Estados + Pydantic + Doble Idempotencia + trace_id)"]
    N8N["n8n (Docker local — SOLO borde: Webhooks, Telegram y Alertas)"] --> API
    API --> RAG["RAG Híbrido en Neon (pgvector + FTS tsvector es/en con RRF + Verificador de Citas)"]
    API -->|"Streamable HTTP interno + Header HMAC (tenant_id, customer_id, trace_id)"| MCP["SafePG-MCP (FastMCP en mismo contenedor — 4 tools, max_tool_calls=3)"]
    MCP -->|"Pool 1: read_only_agent (Vistas security_invoker + RLS + set_config LOCAL)"| PG["Neon Postgres Free (pgvector + auto-wake <1s)"]
    MCP -->|"Pool 2: mcp_audit_writer (INSERT append-only)"| PG
    API --> HITL["Cola Human-in-the-Loop (Reglas determinísticas en Python, nunca el LLM)"]
    API --> N8N
```

### Máquina de Estados Explícita (persistida en Postgres: `tickets` + `ticket_state_transitions`)
* Flujo principal:
  `RECEIVED → CLASSIFYING → RETRIEVING_POLICY → QUERYING_ORDER_MCP → POLICY_VALIDATION`
* Bifurcación en `POLICY_VALIDATION`:
  * Caso seguro y con evidencia verificada → `EXECUTING_ACTION → COMPLETED`
  * Caso de riesgo / reembolso / abstención / conflicto / alerta de seguridad → `NEEDS_HUMAN_APPROVAL` (con `escalation_reason`: `high_risk_refund | low_confidence_abstention | policy_conflict | security_flag`):
    * Si humano aprueba → `APPROVED → EXECUTING_ACTION → COMPLETED`
    * Si humano rechaza → `REJECTED → COMPLETED` *(sin ejecutar acción)*
  * Error irrecuperable tras retries → `FAILED`

### 3 Decisiones Arquitectónicas (ADRs)
1. **ADR-01 — Máquina de estados explícita en FastAPI vs. LangGraph:** Flujo determinístico, persistente, auditable y testeable con Pytest sin dependencias pesadas.
2. **ADR-02 — `n8n` solo en el borde:** `n8n` (en `docker-compose.yml` local + `.json` exportados) maneja integraciones externas (webhooks, Telegram, alertas); `FastAPI` es la única fuente de verdad de estado, reglas y seguridad.
3. **ADR-03 — Herramientas parametrizadas + contexto firmado en `SafePG-MCP` (sin SQL libre ni `sqlglot`):**
   * Eliminar SQL libre elimina la inyección SQL por diseño (sin teatro de regex ni `sqlglot`).
   * **Anti-Confused Deputy & Anti-IDOR:** Ni `tenant_id` ni `customer_id` son parámetros controlados por el LLM; FastAPI los pasa en un header interno firmado (HMAC) sobre Streamable HTTP dentro del mismo contenedor, y el servidor MCP fija `SELECT set_config('app.current_tenant', $1, true);` (`LOCAL`, seguro con PgBouncer) por transacción.
   * En `QUERYING_ORDER_MCP`, el agente elige dinámicamente qué herramientas consultar (`max_tool_calls = 3`), y el mismo servidor `SafePG-MCP` es reutilizable por cualquier cliente MCP estándar.

---

## 3. Diseño de Seguridad de `SafePG-MCP` (2 Roles + 2 Capas)

**4 herramientas parametrizadas expuestas al LLM (sin `tenant_id` ni `customer_id`):**
* `get_order_status(order_id)`
* `get_customer_ticket_history(limit=5)`
* `check_return_eligibility(order_id)`
* `get_sla_summary(days=7)`

**Defensa en profundidad en PostgreSQL (2 roles/pools separados):**
1. **`read_only_agent`:** `default_transaction_read_only = on`, `statement_timeout = 2000ms`, `LIMIT 20`, `SELECT` únicamente sobre vistas con **`WITH (security_invoker = true)`** + **RLS por `app.current_tenant`** (`tenant_mx`, `tenant_us`) + redacción de PII antes de responder al LLM.
2. **`mcp_audit_writer`:** Permiso exclusivo **`INSERT`** en `mcp_audit_logs` (*append-only*, sin `SELECT/UPDATE/DELETE` en otras tablas), registrando `trace_id`, herramienta, parámetros saneados, filas, latencia y resultado.

---

## 4. Plan Semanal (6 Semanas · 2–3 h/día · 6 Ene – 16 Feb 2027)

| Semana | Fechas | Meta concreta | Entregable verificable |
| :--- | :--- | :--- | :--- |
| **Semana 1** | 6–12 Ene | Esquema SQL en Neon (2 tenants, vistas `security_invoker = true`, roles `read_only_agent` + `mcp_audit_writer`, RLS con `set_config` local), **`SafePG-MCP`** (4 tools + auth HMAC) y **10 casos adversariales** en CI con `pgvector:pg16`. | `mcp_server/` blindado + CI verde con pruebas de 2 capas (app + BD). |
| **Semana 2** | 13–19 Ene | 15–20 políticas ES-MX/EN (devoluciones, garantías, CFDI, excepciones), ingesta `pgvector` + FTS `tsvector` con **RRF** + verificador de citas + **15 casos RAG**. | Script reproducible **Baseline vectorial vs. Híbrido RRF**. |
| **Semana 3** | 20–26 Ene | **FastAPI async** + máquina de estados persistente + Pydantic + `trace_id` + doble idempotencia + **HITL determinístico** + conexión interna a `SafePG-MCP` + **25 casos** (triaje + abstención). | Endpoints OpenAPI + flujo HITL completo probado en Pytest. |
| **Semana 4** | 27 Ene–2 Feb | `n8n` local en Docker (webhook + alertas Telegram, `.json` exportados) + **10 casos de resiliencia** (60/60 listos) + **deploy del contenedor único** (FastAPI + MCP) con rate limits. | Backend en vivo + tabla final de **60 evals** (precisión, citas, bloqueo, p50/p95, USD/1k). |
| **Semana 5** | 3–9 Feb | Frontend **"Mission Control"** (1 pantalla: 6 tickets Replay + formulario Live + trazas de estados, llamadas MCP con PII redactada, citas resaltadas, botones HITL, latencia y costo) en **Vercel**. | Demo pública instantánea e irrompible en Vercel. |
| **Semana 6** | 10–16 Feb | README ejecutivo + `"Where This Breaks"` + 3 ADRs + Threat Model + Runbook + **video demo de 90s en inglés** + actualización de CV/LinkedIn/Portafolio y primeras postulaciones. | Proyecto terminado + postulaciones activas a **Wizeline, IBM, Globant, Get on Board y Wellfound**. |
