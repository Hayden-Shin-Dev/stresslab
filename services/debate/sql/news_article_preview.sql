-- Apply before enabling the preview route. API and worker share the existing debate database.
CREATE TABLE IF NOT EXISTS news_article_preview (
    preview_id text PRIMARY KEY,
    user_id text NOT NULL,
    source_url text NOT NULL,
    article jsonb NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '1 hour')
);
CREATE INDEX IF NOT EXISTS news_article_preview_expiry ON news_article_preview (expires_at);

GRANT SELECT, INSERT, DELETE ON news_article_preview TO "id-debate-whatif-dev";
