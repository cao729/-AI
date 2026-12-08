CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE tenants (
 id text PRIMARY KEY, name text NOT NULL, active boolean NOT NULL DEFAULT true,
 expires_at date, review_limit integer NOT NULL DEFAULT 50, page_limit integer NOT NULL DEFAULT 400,
 fee integer NOT NULL DEFAULT 500, payment text NOT NULL DEFAULT '未收款'
);
CREATE TABLE users (
 id text PRIMARY KEY, tenant_id text REFERENCES tenants, email text UNIQUE NOT NULL,
 password text NOT NULL, role text NOT NULL CHECK(role IN ('PLATFORM_ADMIN','LAW_FIRM_LAWYER','ENTERPRISE_LEGAL')),
 tenant_admin boolean NOT NULL DEFAULT false, active boolean NOT NULL DEFAULT true
);
CREATE TABLE auth_links (
 digest text PRIMARY KEY, id text UNIQUE NOT NULL, tenant_id text REFERENCES tenants,
 email text NOT NULL, tenant_admin boolean NOT NULL DEFAULT false, kind text NOT NULL,
 expires_at timestamptz NOT NULL, used_at timestamptz
);
CREATE TABLE reviews (
 id text PRIMARY KEY, tenant_id text NOT NULL REFERENCES tenants, owner text NOT NULL REFERENCES users,
 title text NOT NULL, category text NOT NULL, goal text NOT NULL, counterparty text NOT NULL,
 background text NOT NULL, scope text NOT NULL, members text[] NOT NULL DEFAULT '{}',
 state text NOT NULL DEFAULT 'draft', filename text, object_key text, fingerprint text, page_count integer,
 source text, sections jsonb, findings jsonb NOT NULL DEFAULT '[]', analysis jsonb NOT NULL DEFAULT '{}',
 error text, prior_id text REFERENCES reviews ON DELETE SET NULL, version integer NOT NULL DEFAULT 0,
 created_at timestamptz DEFAULT now(), expires_at timestamptz NOT NULL DEFAULT now()+interval '30 days',
 completed_at timestamptz, idempotency_key text, UNIQUE(tenant_id,owner,idempotency_key)
);
CREATE TABLE exports (
 id text PRIMARY KEY, tenant_id text NOT NULL REFERENCES tenants, review_id text NOT NULL REFERENCES reviews,
 format text NOT NULL, state text NOT NULL, request_key text, UNIQUE(review_id,format,request_key)
);
CREATE TABLE knowledge (
 id text PRIMARY KEY, tenant_id text REFERENCES tenants, name text NOT NULL, content text NOT NULL,
 category text NOT NULL, version text NOT NULL, url text, issuer text, reference text, replaces text,
 active boolean NOT NULL DEFAULT true, created_by text, embedding vector(1024),
 source_key text, source_filename text, source_sha256 char(64),
 search tsvector GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED
);
CREATE INDEX knowledge_search ON knowledge USING gin(search);
CREATE TABLE jobs (
 id text PRIMARY KEY, tenant_id text NOT NULL REFERENCES tenants, target text NOT NULL, kind text NOT NULL,
 state text NOT NULL DEFAULT 'ready', updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX jobs_dispatch ON jobs(state,updated_at);
CREATE TABLE usage (
 id text PRIMARY KEY, tenant_id text NOT NULL REFERENCES tenants, target text NOT NULL, period text NOT NULL,
 kind text NOT NULL, reserved integer NOT NULL DEFAULT 0, units integer NOT NULL DEFAULT 0,
 estimated numeric(12,4) NOT NULL DEFAULT 0, actual numeric(12,4), vendor_id text,
 tokens_in integer NOT NULL DEFAULT 0, tokens_out integer NOT NULL DEFAULT 0
);
CREATE INDEX usage_period ON usage(period,tenant_id,kind);
CREATE TABLE audit (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, tenant_id text, actor text,
 action text NOT NULL,target text NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE exports ENABLE ROW LEVEL SECURITY;
ALTER TABLE knowledge ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_reviews ON reviews USING (tenant_id = current_setting('app.tenant', true));
CREATE POLICY tenant_exports ON exports USING (tenant_id = current_setting('app.tenant', true));
CREATE POLICY knowledge_read ON knowledge FOR SELECT USING (tenant_id IS NULL OR tenant_id = current_setting('app.tenant', true));
CREATE POLICY knowledge_write ON knowledge FOR ALL USING (tenant_id = current_setting('app.tenant', true));
GRANT USAGE ON SCHEMA public TO agentlaw;
GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO agentlaw;
REVOKE ALL ON alembic_version FROM agentlaw;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO agentlaw;

