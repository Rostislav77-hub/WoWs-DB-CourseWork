# Аналітичні запити та аналіз планів виконання (Блок 1: Матчі)

Усі заміри виконано в PostgreSQL за допомогою `EXPLAIN (ANALYZE, BUFFERS)` на базі `game_platform`.

---

## 1. Зведена аналітика по серверах (`get_server_match_summary`)

**Особливість реалізації:** агрегації таблиць `match` та `match_player` рознесені у два незалежні CTE (`match_agg`, `participant_agg`) і приєднані до `server` через `LEFT JOIN`. Це повністю усуває проблему fan-out (розмноження рядків), через яку `AVG(duration)` викривлялась би на користь матчів із більшою кількістю учасників.

```sql
WITH match_agg AS (
    SELECT
        server_id,
        COUNT(match_id) AS total_matches,
        COALESCE(AVG(duration), 0) AS avg_duration
    FROM match
    GROUP BY server_id
),
participant_agg AS (
    SELECT
        m.server_id,
        COUNT(mp.player_id) AS total_participations,
        COALESCE(AVG(mp.score), 0) AS avg_score,
        COALESCE(SUM(mp.kills), 0) AS total_kills
    FROM match m
    JOIN match_player mp ON mp.match_id = m.match_id
    GROUP BY m.server_id
)
SELECT
    s.server_id,
    s.name AS server_name,
    COALESCE(ma.total_matches, 0) AS total_matches,
    COALESCE(ma.avg_duration, 0) AS avg_duration,
    COALESCE(pa.total_participations, 0) AS total_participations,
    COALESCE(pa.avg_score, 0) AS avg_score,
    COALESCE(pa.total_kills, 0) AS total_kills
FROM server s
LEFT JOIN match_agg ma ON ma.server_id = s.server_id
LEFT JOIN participant_agg pa ON pa.server_id = s.server_id
ORDER BY total_matches DESC, s.server_id ASC;
```

**Ключові показники плану:**
- Час виконання верхнього вузла (`Sort`): **`0.979 ms`** (`rows=5`, `Buffers: shared hit=7 read=3`).
- Агрегація виконується в пам'яті через `HashAggregate` (`Batches: 1`, `Memory Usage: 40kB`), без скидання на диск (`external merge`).
- Використання `Seq Scan` + `Hash Left Join` є оптимальним для цього запиту, оскільки формується повний звіт по всіх серверах без фільтрації за `WHERE`.

```text
Sort (cost=144.74..145.04 rows=120 width=608) (actual time=0.975..0.979 rows=5 loops=1)
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=7 read=3
  -> Hash Left Join (cost=128.74..140.59 rows=120 width=608) (actual time=0.923..0.928 rows=5 loops=1)
       -> Hash Left Join (cost=81.99..93.52 rows=120 width=568) (actual time=0.900..0.904 rows=5 loops=1)
            -> Seq Scan on server s (cost=0.00..11.20 rows=120 width=520) (actual time=0.283..0.283 rows=5 loops=1)
            -> Hash -> Subquery Scan on pa -> HashAggregate (Batches: 1, Memory Usage: 40kB)
```

---

## 2. Історія матчів гравця (`get_player_match_history`)

**Особливість реалізації:** вибірка останніх боїв конкретного гравця з пагінацією (`LIMIT / OFFSET`) та приєднанням метаданих матчу й сервера. Історія залишається доступною навіть після soft delete гравця.

```sql
SELECT
    m.match_id,
    m.match_date,
    m.duration,
    s.name AS server_name,
    mp.result,
    mp.score,
    mp.resources_earned,
    mp.kills,
    mp.deaths
FROM match_player mp
JOIN match m ON m.match_id = mp.match_id
JOIN server s ON s.server_id = m.server_id
WHERE mp.player_id = :player_id
ORDER BY m.match_date DESC, m.match_id DESC
LIMIT :limit OFFSET :offset;
```

**Ключові показники плану:**
- Час виконання (`Limit`): **`0.109 ms`** (`rows=3`, `Buffers: shared hit=14 read=3`).
- Повністю відсутній `Seq Scan`: задіяно кастомний індекс **`idx_match_player_player_id`** (`Bitmap Index Scan`, `0.039 ms`, `Heap Blocks: exact=1`) та первинний ключ **`match_pkey`** (`Index Scan`, `0.006 ms`).

```text
Limit (cost=38.12..38.13 rows=4 width=606) (actual time=0.108..0.109 rows=3 loops=1)
  Buffers: shared hit=14 read=3
  -> Sort (Sort Method: quicksort  Memory: 25kB)
       -> Nested Loop
            -> Nested Loop
                 -> Bitmap Heap Scan on match_player mp (Heap Blocks: exact=1)
                      -> Bitmap Index Scan on idx_match_player_player_id (actual time=0.039..0.039 rows=3 loops=1)
                 -> Index Scan using match_pkey on match m (actual time=0.006..0.006 rows=1 loops=3)
```

---

## 3. Топ активних гравців по серверах (`get_top_players_by_server`)

**Особливість реалізації:** обчислення рангу гравців усередині кожного сервера за допомогою віконних функцій `DENSE_RANK() OVER (PARTITION BY server_id ORDER BY rating DESC)` та середнього рейтингу сервера `AVG(rating) OVER (PARTITION BY server_id)` із виключенням soft-deleted акаунтів (`deleted_at IS NULL`).

```sql
WITH ranked_players AS (
    SELECT
        p.player_id,
        p.nickname,
        p.server_id,
        s.name AS server_name,
        p.rating,
        DENSE_RANK() OVER (
            PARTITION BY p.server_id
            ORDER BY p.rating DESC
        ) AS rank_in_server,
        AVG(p.rating) OVER (
            PARTITION BY p.server_id
        ) AS server_avg_rating
    FROM player p
    JOIN server s ON s.server_id = p.server_id
    WHERE p.deleted_at IS NULL
)
SELECT
    player_id,
    nickname,
    server_id,
    server_name,
    rating,
    rank_in_server,
    server_avg_rating
FROM ranked_players
WHERE rank_in_server <= :limit_per_server
ORDER BY server_id ASC, rank_in_server ASC, player_id ASC;
```

**Ключові показники плану:**
- Час виконання (`Incremental Sort`): **`0.075 ms`** (`rows=8`, `Buffers: shared hit=17 read=1`).
- Повністю відсутній `Seq Scan`: спрацював частковий індекс **`idx_player_active_rating`** (відсіює видалених гравців безпосередньо в індексі за `0.022 ms`) та **`server_pkey`**.
- Планувальник застосував `Run Condition: (dense_rank() OVER (?)) <= 5` у вузлі `WindowAgg` (рання зупинка ранжування в межах кожної партиції) та `Incremental Sort` по вже відсортованому ключу `p.server_id`.

```text
Incremental Sort (cost=16.51..16.55 rows=2 width=650) (actual time=0.075..0.075 rows=8 loops=1)
  Presorted Key: p.server_id
  Buffers: shared hit=17 read=1
  -> WindowAgg (Filter: (dense_rank() OVER (?)) <= 5)
       -> WindowAgg (Run Condition: (dense_rank() OVER (?)) <= 5)
            -> Sort (Sort Key: p.server_id, p.rating DESC)
                 -> Nested Loop
                      -> Index Scan using idx_player_active_rating on player p (actual time=0.020..0.022 rows=8 loops=1)
                      -> Index Scan using server_pkey on server s
```