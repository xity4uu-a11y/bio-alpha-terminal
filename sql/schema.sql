-- ============================================================================
-- Bio-Alpha Terminal — Production PostgreSQL Schema
-- Requires PostgreSQL 16+ with pgvector and pg_trgm extensions.
-- Supports hybrid retrieval: full-text search (tsvector + GIN) and
-- semantic vector arbitrage search (pgvector HNSW cosine distance).
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. Core Ingested Intelligence Signals (Normalized across all US Federal APIs)
CREATE TABLE IF NOT EXISTS intelligence_signals (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source              VARCHAR(40)  NOT NULL,          -- clinical_trials | openfda_enforcement | openfda_drugsfda | openfda_event | federal_register_fda | sec_edgar_8k | uspto_odp | google_patents
    external_id         VARCHAR(128) NOT NULL,          -- NCT ID, Patent Pub No, SEC Accession No, FDA Recall/NDA No, FedReg Doc No
    content_hash        VARCHAR(64)  NOT NULL,          -- SHA-256 fingerprint for idempotent upserts
    entity_name         VARCHAR(255) NOT NULL,          -- Sponsor / Assignee / Registrant / Recalling Firm
    ticker              VARCHAR(16),                    -- Resolved public equity ticker if mapped (e.g., ZBIO, LLY, MRNA)
    signal_type         VARCHAR(64)  NOT NULL,          -- trial_terminated | trial_completed | fda_approval | fda_recall | fda_docket | sec_8k_clinical | patent_granted | patent_published
    therapeutic_areas   TEXT[]       NOT NULL DEFAULT '{}',
    title               TEXT         NOT NULL,
    summary             TEXT         NOT NULL DEFAULT '',
    raw_text            TEXT         NOT NULL,
    url                 TEXT         NOT NULL,          -- Canonical verifiable government/registry source URL
    published_at        TIMESTAMPTZ  NOT NULL,
    ingested_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    signal_score        DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    metadata_json       JSONB        NOT NULL DEFAULT '{}'::jsonb,

    -- Auto-maintained weighted full-text search vector (Title A, Entity/Ticker B, Summary/Raw C)
    search_vector       TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('english', COALESCE(title, '')), 'A') ||
        setweight(to_tsvector('english', COALESCE(entity_name, '') || ' ' || COALESCE(ticker, '') || ' ' || COALESCE(external_id, '')), 'B') ||
        setweight(to_tsvector('english', COALESCE(summary, '') || ' ' || LEFT(COALESCE(raw_text, ''), 16000)), 'C')
    ) STORED,

    -- Dense semantic embedding for cross-signal competitor & mechanism arbitrage (OpenAI text-embedding-3-small / 1536d)
    embedding           VECTOR(1536),

    CONSTRAINT uq_signals_source_external UNIQUE (source, external_id)
);

-- Indexes for fast temporal filtering, full-text search, entity lookup, and vector similarity
CREATE INDEX IF NOT EXISTS idx_signals_published_at ON intelligence_signals (published_at DESC);
CREATE INDEX IF NOT EXISTS idx_signals_source_type  ON intelligence_signals (source, signal_type);
CREATE INDEX IF NOT EXISTS idx_signals_entity_trgm  ON intelligence_signals USING GIN (entity_name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_signals_ticker       ON intelligence_signals (ticker) WHERE ticker IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_signals_therapeutics ON intelligence_signals USING GIN (therapeutic_areas);
CREATE INDEX IF NOT EXISTS idx_signals_metadata     ON intelligence_signals USING GIN (metadata_json jsonb_path_ops);
CREATE INDEX IF NOT EXISTS idx_signals_fts          ON intelligence_signals USING GIN (search_vector);
CREATE INDEX IF NOT EXISTS idx_signals_embedding    ON intelligence_signals USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- 2. Generated Daily Bio-Alpha Briefs (Immutable Audit Trail + Citation Ledger)
CREATE TABLE IF NOT EXISTS daily_briefs (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    brief_date              DATE         NOT NULL UNIQUE,
    edition_number          INTEGER      NOT NULL DEFAULT 1,
    headline                TEXT         NOT NULL,
    executive_summary       TEXT         NOT NULL,
    markdown_body           TEXT         NOT NULL,
    html_body               TEXT         NOT NULL DEFAULT '',
    pdf_path                TEXT,
    brief_json              JSONB        NOT NULL,
    citation_audit_json     JSONB        NOT NULL,      -- Deterministic zero-hallucination verification report
    citation_verified       BOOLEAN      NOT NULL DEFAULT FALSE,
    llm_provider            VARCHAR(40)  NOT NULL,
    llm_model               VARCHAR(80)  NOT NULL,
    signals_analyzed        INTEGER      NOT NULL DEFAULT 0,
    dispatched_at           TIMESTAMPTZ,
    created_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_briefs_date ON daily_briefs (brief_date DESC);

-- 3. Subscribers (Institutional Hedge Fund / Biotech VC Inbox Distribution)
CREATE TABLE IF NOT EXISTS subscribers (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email                   VARCHAR(255) NOT NULL UNIQUE,
    full_name               VARCHAR(255),
    firm                    VARCHAR(255),
    tier                    VARCHAR(32)  NOT NULL DEFAULT 'institutional', -- free | pro | institutional
    include_pdf             BOOLEAN      NOT NULL DEFAULT TRUE,
    watchlist_tickers       TEXT[]       NOT NULL DEFAULT '{}',
    active                  BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- 4. Pipeline Run Telemetry (Observability & SLA Tracking for 6:00 AM EST Dispatch)
CREATE TABLE IF NOT EXISTS pipeline_runs (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_type                VARCHAR(32)  NOT NULL,      -- ingest | analyze | full_daily
    status                  VARCHAR(24)  NOT NULL,      -- running | succeeded | partial | failed
    started_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    completed_at            TIMESTAMPTZ,
    signals_fetched         INTEGER      NOT NULL DEFAULT 0,
    signals_persisted       INTEGER      NOT NULL DEFAULT 0,
    source_stats_json       JSONB        NOT NULL DEFAULT '{}'::jsonb,
    error_message           TEXT
);

CREATE INDEX IF NOT EXISTS idx_pipeline_runs_started ON pipeline_runs (started_at DESC);
