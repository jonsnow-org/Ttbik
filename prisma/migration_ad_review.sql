-- Automatic review of paid site banners (2026-12-15). The table is created on first use by src/lib/adAutoReview.ts; run this only to create it ahead of time.
CREATE TABLE IF NOT EXISTS ad_reviews (code TEXT PRIMARY KEY, verdict TEXT NOT NULL, reasons TEXT NOT NULL DEFAULT '', soft TEXT NOT NULL DEFAULT '', attempts INT NOT NULL DEFAULT 1, first_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now());
ALTER TABLE ad_reviews ENABLE ROW LEVEL SECURITY;
