-- Proof-of-payment ledger (2026-12-15). Created on first use by src/lib/moneyLog.ts; run only to create it ahead of time.
CREATE TABLE IF NOT EXISTS payment_log (id BIGSERIAL PRIMARY KEY, product TEXT NOT NULL, ref TEXT NOT NULL, usd DOUBLE PRECISION NOT NULL, via TEXT NOT NULL, proof TEXT, at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE UNIQUE INDEX IF NOT EXISTS payment_log_ref ON payment_log (product, ref);
ALTER TABLE payment_log ENABLE ROW LEVEL SECURITY;
