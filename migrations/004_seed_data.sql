INSERT INTO server (server_id, name, region, max_capacity) VALUES
    (1, 'EU-Central-1', 'Europe',        15000),
    (2, 'EU-West-2',    'Europe',        12000),
    (3, 'NA-East-1',    'North America', 10000),
    (4, 'ASIA-Tokyo-1', 'Asia',          20000),
    (5, 'UA-Kyiv-Test', 'Europe',         5000)
ON CONFLICT (server_id) DO NOTHING;

INSERT INTO player (player_id, server_id, nickname, email, created_at, level, rating) VALUES
    (1, 1, 'Rostislav77',  'rostyslav@example.com', '2026-09-01 14:20:00', 25, 1850),
    (2, 1, 'DianaStar',    'diana@example.com',     '2026-09-02 18:10:00', 22, 1720),
    (3, 2, 'AlexVanguard', 'alex.v@example.com',    '2026-09-10 11:05:00', 15, 1410),
    (4, 3, 'NightHunter',  'hunter@example.com',    '2026-09-15 21:45:00', 30, 2100),
    (5, 1, 'CyberPartner', 'partner@example.com',   '2026-09-20 09:30:00', 18, 1560),
    (6, 3, 'IronAdmiral',  'admiral@example.com',   '2026-09-22 16:00:00', 27, 1940),
    (7, 4, 'YamatoSpirit', 'yamato@example.com',    '2026-09-25 12:15:00', 24, 1790),
    (8, 2, 'SeaWolf',      'seawolf@example.com',   '2026-09-28 20:40:00', 12, 1280)
ON CONFLICT (player_id) DO NOTHING;

INSERT INTO item (item_id, name, category, characteristics) VALUES
    (1, 'Napoli',      'Ship',      'Heavy Cruiser, Caliber: 254mm, Speed: 35.5 knots, Exhaust Smoke Generator'),
    (2, 'Schlieffen',  'Ship',      'Battleship, Caliber: 420mm, Secondary Battery Range: 12.5km, Torpedoes'),
    (3, 'Conde',       'Ship',      'Super Cruiser, Caliber: 240mm, Burst Fire Mode, Speed: 35 knots'),
    (4, 'Des Moines',  'Ship',      'Heavy Cruiser, Caliber: 203mm, Fast Reload, Surveillance Radar'),
    (5, 'Commander_X', 'Character', 'Special Fleet Commander, +10% Reload Speed, +5% Survivability'),
    (6, 'Admiral_K',   'Character', 'Legendary Commander, Enhanced Torpedo Reload and Concealment'),
    (7, 'Steel_Ingot', 'Resource',  'Rare crafting and upgrade currency earned in ranked matches')
ON CONFLICT (item_id) DO NOTHING;

INSERT INTO player_inventory (player_id, item_id, quantity, item_level, acquired_date) VALUES
    (1, 1,   1,   10, '2026-09-05'),
    (1, 3,   1,   11, '2026-09-10'),
    (1, 7, 450, NULL, '2026-09-06'),
    (2, 3,   1,   10, '2026-09-08'),
    (2, 5,   1,   21, '2026-09-09'),
    (2, 7, 320, NULL, '2026-09-11'),
    (3, 2,   1,   10, '2026-09-12'),
    (3, 7, 150, NULL, '2026-09-13'),
    (4, 4,   1,   10, '2026-09-16'),
    (4, 6,   1,   19, '2026-09-17'),
    (4, 7, 800, NULL, '2026-09-18'),
    (5, 1,   1,    9, '2026-09-21'),
    (6, 2,   1,   10, '2026-09-23'),
    (7, 1,   1,   10, '2026-09-26')
ON CONFLICT (player_id, item_id) DO NOTHING;

INSERT INTO match (match_id, server_id, match_date, duration) VALUES
    (1, 1, '2026-10-01 19:00:00',  920),
    (2, 1, '2026-10-01 19:30:00', 1050),
    (3, 2, '2026-10-02 20:15:00',  840),
    (4, 1, '2026-10-03 21:00:00', 1180),
    (5, 3, '2026-10-04 22:10:00',  760),
    (6, 3, '2026-10-05 18:45:00',  990),
    (7, 4, '2026-10-06 14:20:00',  870)
ON CONFLICT (match_id) DO NOTHING;

INSERT INTO match_player (match_id, player_id, result, score, resources_earned, kills, deaths) VALUES
    (1, 1, 'Victory', 2450, 120, 4, 0),
    (1, 2, 'Victory', 2180, 110, 3, 0),
    (1, 3, 'Defeat',  1340,  50, 1, 1),
    (2, 1, 'Victory', 2690, 150, 5, 0),
    (2, 5, 'Defeat',  1520,  60, 1, 1),
    (3, 4, 'Victory', 2810, 160, 4, 0),
    (3, 8, 'Defeat',   980,  35, 0, 1),
    (4, 5, 'Draw',    1600,  80, 2, 1),
    (4, 2, 'Draw',    1750,  85, 2, 0),
    (5, 4, 'Victory', 2540, 140, 3, 0),
    (5, 6, 'Victory', 2390, 130, 3, 1),
    (6, 6, 'Defeat',  1480,  55, 1, 1),
    (6, 4, 'Victory', 2710, 155, 4, 0),
    (7, 7, 'Victory', 2290, 125, 3, 0),
    (7, 1, 'Defeat',  1620,  70, 2, 1)
ON CONFLICT (match_id, player_id) DO NOTHING;

SELECT setval(pg_get_serial_sequence('server', 'server_id'), COALESCE((SELECT MAX(server_id) FROM server), 1));
SELECT setval(pg_get_serial_sequence('player', 'player_id'), COALESCE((SELECT MAX(player_id) FROM player), 1));
SELECT setval(pg_get_serial_sequence('item',   'item_id'),   COALESCE((SELECT MAX(item_id)   FROM item),   1));
SELECT setval(pg_get_serial_sequence('match',  'match_id'),  COALESCE((SELECT MAX(match_id)  FROM match),  1));