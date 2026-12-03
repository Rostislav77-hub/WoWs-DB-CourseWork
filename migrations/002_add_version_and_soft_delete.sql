SET LOCAL lock_timeout = '2s';

ALTER TABLE player
    ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP NULL;

ALTER TABLE player
    ADD CONSTRAINT ck_player_version_positive
    CHECK (version > 0) NOT VALID;