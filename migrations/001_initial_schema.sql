-- Базова схема з ЛР №2 (6 таблиць у 3НФ)
CREATE TABLE IF NOT EXISTS server (
    server_id    SERIAL PRIMARY KEY,
    name         VARCHAR(255) NOT NULL UNIQUE,
    region       VARCHAR(50)  NOT NULL,
    max_capacity INTEGER      NOT NULL CHECK (max_capacity > 0)
);

CREATE TABLE IF NOT EXISTS player (
    player_id  SERIAL PRIMARY KEY,
    server_id  INTEGER      NOT NULL,
    nickname   VARCHAR(32)  NOT NULL UNIQUE,
    email      VARCHAR(255) NOT NULL UNIQUE,
    created_at TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    level      INTEGER      NOT NULL DEFAULT 1 CHECK (level > 0),
    rating     INTEGER      NOT NULL DEFAULT 1000 CHECK (rating >= 0),
    CONSTRAINT fk_player_server
        FOREIGN KEY (server_id) REFERENCES server(server_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
);

CREATE TABLE IF NOT EXISTS item (
    item_id         SERIAL PRIMARY KEY,
    name            VARCHAR(255) NOT NULL UNIQUE,
    category        VARCHAR(50)  NOT NULL CHECK (category IN ('Character', 'Ship', 'Resource')),
    characteristics TEXT
);

CREATE TABLE IF NOT EXISTS player_inventory (
    player_id     INTEGER NOT NULL,
    item_id       INTEGER NOT NULL,
    quantity      INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
    item_level    INTEGER NULL CHECK (item_level IS NULL OR item_level >= 0),
    acquired_date DATE    NOT NULL DEFAULT CURRENT_DATE,
    CONSTRAINT pk_player_inventory
        PRIMARY KEY (player_id, item_id),
    CONSTRAINT fk_inventory_player
        FOREIGN KEY (player_id) REFERENCES player(player_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_inventory_item
        FOREIGN KEY (item_id) REFERENCES item(item_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
);

CREATE TABLE IF NOT EXISTS match (
    match_id   SERIAL PRIMARY KEY,
    server_id  INTEGER   NOT NULL,
    match_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    duration   INTEGER   NOT NULL CHECK (duration > 0),
    CONSTRAINT fk_match_server
        FOREIGN KEY (server_id) REFERENCES server(server_id)
        ON DELETE RESTRICT ON UPDATE CASCADE
);

CREATE TABLE IF NOT EXISTS match_player (
    match_id         INTEGER     NOT NULL,
    player_id        INTEGER     NOT NULL,
    result           VARCHAR(20) NOT NULL CHECK (result IN ('Victory', 'Defeat', 'Draw')),
    score            INTEGER     NOT NULL DEFAULT 0 CHECK (score >= 0),
    resources_earned INTEGER     NOT NULL DEFAULT 0 CHECK (resources_earned >= 0),
    kills            INTEGER     NOT NULL DEFAULT 0 CHECK (kills >= 0),
    deaths           INTEGER     NOT NULL DEFAULT 0 CHECK (deaths >= 0),
    CONSTRAINT pk_match_player
        PRIMARY KEY (match_id, player_id),
    CONSTRAINT fk_mp_match
        FOREIGN KEY (match_id) REFERENCES match(match_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_mp_player
        FOREIGN KEY (player_id) REFERENCES player(player_id)
        ON DELETE CASCADE ON UPDATE CASCADE
);