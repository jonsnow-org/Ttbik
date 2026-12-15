-- Bot template sales and licenses (2026-12-15). Tables are created on first use by src/lib/templateSales.ts; run this only to create them ahead of time.
CREATE TABLE IF NOT EXISTS tpl_orders (id TEXT PRIMARY KEY, buyer_id TEXT NOT NULL, template TEXT NOT NULL, plan TEXT NOT NULL, usd DOUBLE PRECISION NOT NULL, bot_id TEXT, status TEXT NOT NULL DEFAULT 'PENDING', code TEXT UNIQUE, via TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), paid_at TIMESTAMPTZ, redeemed_bot TEXT);
CREATE TABLE IF NOT EXISTS bot_license (bot_id TEXT PRIMARY KEY, template TEXT NOT NULL, plan TEXT NOT NULL, owner_id TEXT NOT NULL, expires_at TIMESTAMPTZ, reminded INT NOT NULL DEFAULT 0, notified_expired BOOLEAN NOT NULL DEFAULT false, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now());
ALTER TABLE tpl_orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE bot_license ENABLE ROW LEVEL SECURITY;
