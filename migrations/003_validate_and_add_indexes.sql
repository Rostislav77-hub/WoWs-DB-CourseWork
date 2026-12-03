-- no-transaction
SET lock_timeout = '5s';

ALTER TABLE player
    VALIDATE CONSTRAINT ck_player_version_positive;

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_player_server_id
    ON player (server_id);

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_player_active_rating
    ON player (rating DESC)
    WHERE deleted_at IS NULL;

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_match_server_date
    ON match (server_id, match_date DESC);

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_match_player_player_id
    ON match_player (player_id);

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_player_inventory_item_id
    ON player_inventory (item_id);

RESET lock_timeout;