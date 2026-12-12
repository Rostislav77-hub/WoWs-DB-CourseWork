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

# Аналітичні запити та аналіз планів виконання (Блок 2: Гравці, сервери та інвентар)

Для демонстрації реального впливу індексів заміри Блоку 2 виконано через `EXPLAIN (ANALYZE, BUFFERS)` на синтетичному наборі даних (**50 серверів, 50 предметів, 20 000 гравців (≈14% із `deleted_at IS NOT NULL`), 20 000 записів у `player_inventory`**) у межах транзакції з попереднім `ANALYZE` та подальшим `ROLLBACK`.

### Зведена таблиця результатів (Блок 2)

| Запит | Індекс | Без індексу (Plan / Time) | З індексом (Plan / Time) | Ефект |
| :--- | :--- | :--- | :--- | :--- |
| **4.** Топ-20 активних гравців за рейтингом | `idx_player_active_rating` *(partial)* | `Seq Scan` + `Sort (top-N heapsort)` — **5.166 ms** (`hit=267`) | `Index Scan` — **0.048 ms** (`hit=22`) | **×107.6 швидше**, у 12 разів менше сторінок |
| **5.** Кількість активних гравців на сервері | `idx_player_server_id` | `Seq Scan` (`removed=19665`) — **1.255 ms** | `Bitmap Index Scan` + `Bitmap Heap Scan` — **0.300 ms** | **×4.2 швидше**, відсіяно зайві сервери |
| **6.** Власники предмета серед активних гравців | `idx_player_inventory_item_id` | `Seq Scan` по `player_inventory` (`0.716 ms`, `removed=19614`), разом **3.691 ms** | `Bitmap Index Scan` (`0.153 ms`), разом **3.157 ms** | **×4.7 швидше** сканування інвентарю (**×1.17** загалом) |

---

## 4. Топ-20 активних гравців за рейтингом (`list_players`)

**Особливість реалізації:** вибірка найсильніших активних гравців із фільтрацією `deleted_at IS NULL` та пагінацією. Частковий індекс `idx_player_active_rating` (`ON player (rating DESC) WHERE deleted_at IS NULL`) повністю покриває умову фільтрації та порядок сортування.

```sql
SELECT player_id, server_id, nickname, rating
FROM player
WHERE deleted_at IS NULL
ORDER BY rating DESC
LIMIT 20;
```

**Ключові показники плану:**
- **Без індексу:** **`5.166 ms`** (`Seq Scan` + `top-N heapsort`, `Buffers: shared hit=267`, відфільтровано `2857` soft-deleted рядків).
- **З індексом `idx_player_active_rating`:** **`0.048 ms`** (`Index Scan`, `Buffers: shared hit=22`) — прискорення у **107.6 раза** за рахунок повного усунення вузла `Sort` та читання лише перших 20 записів.

**Без індексу:**
```text
Limit  (cost=923.46..923.51 rows=20 width=25) (actual time=5.134..5.138 rows=20 loops=1)
  Buffers: shared hit=267
  ->  Sort  (cost=923.46..966.34 rows=17151 width=25) (actual time=5.132..5.134 rows=20 loops=1)
        Sort Key: rating DESC
        Sort Method: top-N heapsort  Memory: 27kB
        Buffers: shared hit=267
        ->  Seq Scan on player  (cost=0.00..467.08 rows=17151 width=25) (actual time=0.006..3.304 rows=17151 loops=1)
              Filter: (deleted_at IS NULL)
              Rows Removed by Filter: 2857
              Buffers: shared hit=267
Planning Time: 0.103 ms
Execution Time: 5.166 ms
```

**З індексом `idx_player_active_rating`:**
```text
Limit  (cost=0.29..2.10 rows=20 width=25) (actual time=0.009..0.027 rows=20 loops=1)
  Buffers: shared hit=22
  ->  Index Scan using idx_player_active_rating on player  (cost=0.29..1553.55 rows=17151 width=25) (actual time=0.008..0.025 rows=20 loops=1)
        Buffers: shared hit=22
Planning Time: 0.163 ms
Execution Time: 0.048 ms
```

---

## 5. Підрахунок активних гравців на сервері (`count_active_players_on_server`)

**Особливість реалізації:** запит виконується всередині атомарної транзакції `register_player` після блокування рядка сервера (`SELECT ... FOR UPDATE`) для перевірки обмеження `max_capacity`. Індекс `idx_player_server_id` дозволяє не сканувати гравців інших серверів.

```sql
SELECT COUNT(*)
FROM player
WHERE server_id = :sid
  AND deleted_at IS NULL;
```

**Ключові показники плану:**
- **Без індексу:** **`1.255 ms`** (`Seq Scan` по всій таблиці `player`, `Rows Removed by Filter: 19665`).
- **З індексом `idx_player_server_id`:** **`0.300 ms`** (`Bitmap Index Scan` за `0.026 ms` знаходить 400 рядків сервера, після чого `Bitmap Heap Scan` відфільтровує 57 видалених) — прискорення у **4.2 раза**.

**Без індексу:**
```text
Aggregate  (cost=517.96..517.97 rows=1 width=8) (actual time=1.239..1.240 rows=1 loops=1)
  Buffers: shared hit=267
  ->  Seq Scan on player  (cost=0.00..517.10 rows=343 width=0) (actual time=0.012..1.223 rows=343 loops=1)
        Filter: ((deleted_at IS NULL) AND (server_id = '57'::smallint))
        Rows Removed by Filter: 19665
        Buffers: shared hit=267
Planning Time: 0.054 ms
Execution Time: 1.255 ms
```

**З індексом `idx_player_server_id`:**
```text
Aggregate  (cost=292.99..293.00 rows=1 width=8) (actual time=0.285..0.286 rows=1 loops=1)
  Buffers: shared hit=272
  ->  Bitmap Heap Scan on player  (cost=7.37..292.14 rows=343 width=0) (actual time=0.050..0.272 rows=343 loops=1)
        Recheck Cond: (server_id = '57'::smallint)
        Filter: (deleted_at IS NULL)
        Rows Removed by Filter: 57
        Heap Blocks: exact=267
        Buffers: shared hit=272
        ->  Bitmap Index Scan on idx_player_server_id  (cost=0.00..7.29 rows=400 width=0) (actual time=0.026..0.026 rows=400 loops=1)
              Index Cond: (server_id = '57'::smallint)
              Buffers: shared hit=5
Planning Time: 0.065 ms
Execution Time: 0.300 ms
```

---

## 6. Популярність предмета серед активних гравців (`get_item_popularity_stats`)

**Особливість реалізації:** складений первинний ключ `player_inventory(player_id, item_id)` ефективний для пошуку за `player_id`, але не допомагає при фільтрації лише за другою колонкою `item_id`. Окремий B-Tree індекс `idx_player_inventory_item_id` закриває цей сценарій.

```sql
SELECT
    COUNT(pi.player_id) AS owners_count,
    COALESCE(SUM(pi.quantity), 0) AS total_quantity,
    AVG(pi.item_level) AS avg_item_level
FROM player_inventory pi
JOIN player p
  ON p.player_id = pi.player_id
 AND p.deleted_at IS NULL
WHERE pi.item_id = :iid;
```

**Ключові показники плану:**
- **Без індексу:** **`3.691 ms`** загалом; сканування `player_inventory` займає **`0.716 ms`** через `Seq Scan` (`Rows Removed by Filter: 19614`).
- **З індексом `idx_player_inventory_item_id`:** **`3.157 ms`** загалом; читання `player_inventory` скоротилося до **`0.153 ms`** (`Bitmap Index Scan` за `0.011 ms`, прискорення етапу читання інвентарю у **4.7 раза**). Решта часу (~1.95 ms) припадає на `Hash Join` з таблицею `player`; на більших обсягах даних планувальник переходить на `Nested Loop` по PK `player(player_id)`.

**Без індексу:**
```text
Aggregate  (cost=897.86..897.87 rows=1 width=48) (actual time=3.661..3.663 rows=1 loops=1)
  Buffers: shared hit=395
  ->  Hash Join  (cost=383.18..895.29 rows=343 width=12) (actual time=0.771..3.624 rows=343 loops=1)
        Hash Cond: (p.player_id = pi.player_id)
        Buffers: shared hit=395
        ->  Seq Scan on player p  (cost=0.00..467.08 rows=17151 width=4) (actual time=0.004..1.837 rows=17151 loops=1)
              Filter: (deleted_at IS NULL)
              Rows Removed by Filter: 2857
              Buffers: shared hit=267
        ->  Hash  (cost=378.18..378.18 rows=400 width=12) (actual time=0.754..0.755 rows=400 loops=1)
              Buckets: 1024  Batches: 1  Memory Usage: 26kB
              Buffers: shared hit=128
              ->  Seq Scan on player_inventory pi  (cost=0.00..378.18 rows=400 width=12) (actual time=0.004..0.716 rows=400 loops=1)
                    Filter: (item_id = '58'::smallint)
                    Rows Removed by Filter: 19614
                    Buffers: shared hit=128
Planning Time: 0.258 ms
Execution Time: 3.691 ms
```

**З індексом `idx_player_inventory_item_id`:**
```text
Aggregate  (cost=660.08..660.09 rows=1 width=48) (actual time=3.127..3.131 rows=1 loops=1)
  Buffers: shared hit=397
  ->  Hash Join  (cost=145.39..657.50 rows=343 width=12) (actual time=0.196..3.089 rows=343 loops=1)
        Hash Cond: (p.player_id = pi.player_id)
        Buffers: shared hit=397
        ->  Seq Scan on player p  (cost=0.00..467.08 rows=17151 width=4) (actual time=0.003..1.956 rows=17151 loops=1)
              Filter: (deleted_at IS NULL)
              Rows Removed by Filter: 2857
              Buffers: shared hit=267
        ->  Hash  (cost=140.39..140.39 rows=400 width=12) (actual time=0.182..0.183 rows=400 loops=1)
              Buckets: 1024  Batches: 1  Memory Usage: 26kB
              Buffers: shared hit=130
              ->  Bitmap Heap Scan on player_inventory pi  (cost=7.39..140.39 rows=400 width=12) (actual time=0.023..0.153 rows=400 loops=1)
                    Recheck Cond: (item_id = '58'::smallint)
                    Heap Blocks: exact=128
                    Buffers: shared hit=130
                    ->  Bitmap Index Scan on idx_player_inventory_item_id  (cost=0.00..7.29 rows=400 width=0) (actual time=0.011..0.011 rows=400 loops=1)
                          Index Cond: (item_id = '58'::smallint)
                          Buffers: shared hit=2
Planning Time: 0.266 ms
Execution Time: 3.157 ms
```