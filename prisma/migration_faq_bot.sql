-- FAQ_BOT («بوت المعرفة»): the knowledge base and the bot's own log/state. These tables are also created on first use by src/lib/knowledge.ts and src/lib/faqBotLogic.ts
-- (CREATE TABLE IF NOT EXISTS), exactly like the creator hub (prisma/migration_hub_creator.sql); running this file in Supabase is optional and idempotent.
-- Row-level security is on with no policies: only the app's own connection can read them (Supabase's anon REST gets nothing).
CREATE TABLE IF NOT EXISTS kb_chunks (id bigserial PRIMARY KEY, scope text NOT NULL, doc text NOT NULL, ord int NOT NULL, title text, body text NOT NULL, created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS kb_chunks_scope_doc ON kb_chunks (scope, doc, ord);
CREATE TABLE IF NOT EXISTS faq_log (id bigserial PRIMARY KEY, bot_id text NOT NULL, uid text NOT NULL, question text NOT NULL, answered boolean NOT NULL, engine text, ms int, created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS faq_log_bot ON faq_log (bot_id, created_at DESC);
CREATE TABLE IF NOT EXISTS faq_state (bot_id text NOT NULL, uid text NOT NULL, state jsonb NOT NULL DEFAULT '{}'::jsonb, updated_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (bot_id, uid));
ALTER TABLE kb_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE faq_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE faq_state ENABLE ROW LEVEL SECURITY;
