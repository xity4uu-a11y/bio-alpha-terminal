# Bio-Alpha Terminal — Headless Biotech, Patent, FDA & SEC 8-K Intelligence Engine

[![Live Terminal Demo](https://img.shields.io/badge/LIVE_TERMINAL-Launch_Bio--Alpha_Web_App-10b981?style=for-the-badge&logo=vercel&logoColor=white)](https://xity4uu-a11y.github.io/bio-alpha-terminal/)
[![Citation Guardrail](https://img.shields.io/badge/Citations-100%25_Verified_%7C_0_Hallucinations-0ea5e9?style=for-the-badge)](https://xity4uu-a11y.github.io/bio-alpha-terminal/)
[![Python 3.11+](https://img.shields.io/badge/Backend-Python_3.11_%2B_FastAPI_%2B_pgvector-3b82f6?style=for-the-badge)](./src/bio_alpha)
[![Next.js 15](https://img.shields.io/badge/Dashboard-Next.js_15_%2B_TypeScript-0f172a?style=for-the-badge)](./web)

> **Live Interactive Website:** 👉 **[https://xity4uu-a11y.github.io/bio-alpha-terminal/](https://xity4uu-a11y.github.io/bio-alpha-terminal/)**  
> Open the live terminal directly in your browser to explore real verified US Federal filings (**SEC EDGAR 8-K, ClinicalTrials.gov v2, OpenFDA Recalls & Approvals, Federal Register FDA Withdrawals, and Hatch-Waxman Patent Extensions**), click **▶ RUN LIVE FEDERAL SCAN** to pull fresh regulatory records live from `.gov` APIs in real time, inspect the **Competitor Arbitrage Radar**, test the **Zero-Hallucination Citation Guardrail**, and preview the **6:00 AM EST Institutional Inbox Brief**.

---

## Why Bio-Alpha Terminal? (Hyper-Technical Data Arbitrage)

Generic AI news generators fail because they recycle public articles and hallucinate facts. **Bio-Alpha Terminal** (*Intelligence Agency #1* under *The Headless Intelligence & Media Conglomerate*) operates on **Primary Source Regulatory & IP Arbitrage**:

1. **Phase 1 — Async US Federal & Patent Ingestion Swarm (`src/bio_alpha/ingestion/`):** Concurrently harvests raw primary filings across 5 federal/IP registries, parses HTML exhibits & PDFs, deduplicates by SHA-256 content hash, and persists to **PostgreSQL 16 + `pgvector` (HNSW) + `tsvector` (GIN)** (with zero-config async SQLite fallback).
2. **Phase 2 — AI Arbitrage Reasoning + Deterministic Citation Gate (`src/bio_alpha/reasoning/`):** Cross-references filings against a therapeutic peer graph (e.g., Company X's Phase 2/3 clinical setback or FDA NDA withdrawal → second-order `BULLISH`/`BEARISH` valuation impact on public peers). Every brief passes through `CitationVerifier`, which verifies every NCT ID, SEC Accession Number, FDA Recall/NDA ID, Patent ID, and URL against the raw ingested corpus — **automatically blocking email dispatch if a hallucination is detected**.
3. **Inbox-First Institutional Dispatch (`src/bio_alpha/dispatch/`):** Renders a Bloomberg/Matt-Levine-style **Jinja2 HTML Email**, compiles a multi-page **ReportLab Institutional PDF**, and dispatches via **Resend / SendGrid** on an **APScheduler 6:00 AM EST** cron inside FastAPI.
4. **Phase 3 — Financial-Grade Next.js Web Terminal (`web/` → live on GitHub Pages):** Interactive dashboard featuring Daily Alpha Briefs, Competitor Impact Radar, FDA Catalysts & Trials Calendar, Patent Moat Alerts, Live Signal Explorer with Raw Filing Inspector, 6 AM Inbox Preview, and in-browser live `.gov` API scanning.

---

## Verified US Federal & Patent Public APIs

| Data Pillar | Primary Endpoint | Auth / Policy | Signals Extracted |
| :--- | :--- | :--- | :--- |
| **Clinical Trials** | `https://clinicaltrials.gov/api/v2/studies` | Free, keyless (`ACAO: *`) | Industry Phase 1/2/3 terminations (`whyStopped`), suspensions, completions, posted results (`NCT########`) |
| **FDA Recalls & Approvals** | `https://api.fda.gov/drug/enforcement.json`<br>`https://api.fda.gov/drug/drugsfda.json`<br>`https://api.fda.gov/drug/event.json` | Free (`ACAO: *`; optional `OPENFDA_API_KEY` raises limit to 120k/day) | Class I/II/III sterile & drug recalls, NDA/BLA approvals, serious FAERS safety reports |
| **FDA Dockets & Withdrawals** | `https://www.federalregister.gov/api/v1/documents.json` | Free, keyless (`ACAO: *`) | FDA NDA withdrawals (e.g., OXBRYTA), advisory committees, regulatory rules |
| **SEC EDGAR 8-K + Exhibits** | `https://efts.sec.gov/LATEST/search-index` + `https://www.sec.gov/Archives/edgar/data/...` | Free (`SEC_USER_AGENT` header per SEC Fair Access) | Biotech/Pharma (SIC `2834/2835/2836`) Form 8-K & EX-99 clinical readouts, CRLs, clinical holds |
| **US Pharma Patents / PTE** | Primary: `https://api.uspto.gov/api/v1/patent/applications/search`<br>Fallbacks: Google Patents XHR + FDA/USPTO Hatch-Waxman PTE | Free `USPTO_API_KEY` via USPTO ODP (`data.uspto.gov`), or automatic keyless fallback | US pharma/biotech patent grants & Hatch-Waxman patent-term extension determinations |

---

## Repository Structure

```text
├── sql/schema.sql                      # Production PostgreSQL 16 + pgvector HNSW + tsvector GIN schema
├── docker-compose.yml                  # One-command PostgreSQL 16 + pgvector container
├── src/bio_alpha/
│   ├── ingestion/                      # Async httpx collectors + rate limiter + retry + HTML/PDF parsers
│   ├── db/                             # SQLAlchemy 2.0 async ORM + hybrid FTS/vector repository
│   ├── reasoning/                      # System prompt, competitor graph, LLM client, CitationVerifier
│   ├── dispatch/                       # Jinja2 HTML email template, ReportLab PDF, Resend/SendGrid
│   ├── api/app.py                      # FastAPI service + APScheduler 6:00 AM EST daily cron
│   └── cli.py                          # CLI: ingest | analyze | run-daily | serve
├── web/                                # Phase 3 Next.js 15 + TypeScript + Tailwind Bio-Alpha Terminal
├── docs/                               # Static export served live via GitHub Pages
├── scripts/sync_web_data.py            # Syncs latest live Python ingestion outputs into web/public/data/
└── tests/                              # Full pytest unit & integration test suite (10/10 passing)
```

---

## Quick Start (Local Backend + Live Frontend)

### 1. Run the Python Ingestion & Reasoning Swarm
```bash
python -m venv .venv
# Windows: .\.venv\Scripts\pip install -e ".[dev]"
# macOS/Linux: source .venv/bin/activate && pip install -e ".[dev]"

cp .env.example .env
# Optional: add OPENAI_API_KEY / ANTHROPIC_API_KEY / GEMINI_API_KEY, USPTO_API_KEY, RESEND_API_KEY

# Optional: start PostgreSQL 16 + pgvector
docker compose up -d postgres

# Run full daily pipeline (Ingest -> Reason -> Citation Gate -> MD / HTML / PDF)
bio-alpha run-daily --hours 24 --max-per-source 12

# Start FastAPI API + 6:00 AM EST APScheduler cron
bio-alpha serve --host 127.0.0.1 --port 8000
```

### 2. Sync Fresh Data & Run the Next.js Web Terminal
```bash
python scripts/sync_web_data.py
cd web
npm install
npm run dev          # Local dev at http://localhost:3000
npm run build:pages  # Re-export static GitHub Pages bundle into ../docs/
```

### 3. Run Automated Tests & Linter
```bash
pytest -v
ruff check src tests
```

---

*Disclaimer: Bio-Alpha Terminal aggregates verified public US federal regulatory, clinical, SEC, and patent records for institutional research and educational demonstration. Not investment advice.*
