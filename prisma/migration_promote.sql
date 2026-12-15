-- Direct-pay promotion of store listings and job postings (2026-12-15). Tables are created on first use by src/lib/promote.ts; run this only to create them ahead of time.
CREATE TABLE IF NOT EXISTS promo_orders (id TEXT PRIMARY KEY, kind TEXT NOT NULL, ref_id TEXT NOT NULL, owner_id TEXT NOT NULL, bot_id TEXT, plan TEXT NOT NULL, usd DOUBLE PRECISION NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING', via TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), paid_at TIMESTAMPTZ);
CREATE TABLE IF NOT EXISTS promo_active (kind TEXT NOT NULL, ref_id TEXT NOT NULL, until TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (kind, ref_id));
ALTER TABLE promo_orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE promo_active ENABLE ROW LEVEL SECURITY;
