# Схема бази даних (`WoWs-DB-CourseWork`)

Схема спроєктована у **третій нормальній формі (3НФ)** та складається із 6 таблиць у **PostgreSQL 16**. Еволюція схеми реалізована через версіоновані SQL-міграції (`migrations/001`–`004`).

## ER-діаграма

```mermaid
erDiagram
    server ||--o{ player : "has"
    server ||--o{ match : "hosts"
    player ||--o{ player_inventory : "owns"
    item ||--o{ player_inventory : "included_in"
    match ||--o{ match_player : "includes"
    player ||--o{ match_player : "participates"

    server {
        serial server_id PK
        varchar name UK
        varchar region
        int max_capacity
    }

    player {
        serial player_id PK
        int server_id FK
        varchar nickname UK
        varchar email UK
        timestamp created_at
        int level
        int rating
        int version
        timestamp deleted_at
    }

    item {
        serial item_id PK
        varchar name UK
        varchar category
        text characteristics
    }

    player_inventory {
        int player_id PK,FK
        int item_id PK,FK
        int quantity
        int item_level
        date acquired_date
    }

    match {
        serial match_id PK
        int server_id FK
        timestamp match_date
        int duration
    }

    match_player {
        int match_id PK,FK
        int player_id PK,FK
        varchar result
        int score
        int resources_earned
        int kills
        int deaths
    }
```

---

## Опис таблиць та ключових рішень

1. **`server`** — довідник ігрових серверів (`region`, `max_capacity`). Ліміт місткості контролюється в транзакції реєстрації гравця (`SELECT ... FOR UPDATE`). Видалення сервера за наявності гравців або матчів заблоковано через `ON DELETE RESTRICT`.
2. **`player`** — профілі гравців. Підтримує два ключові механізми, додані міграцією `002`:
   * **Soft Delete** (`deleted_at TIMESTAMP NULL`) — видалені акаунти не руйнують історію матчів і звільняють слоти на сервері.
   * **Optimistic Locking** (`version INTEGER DEFAULT 1`) — захищає рейтинг від втрати оновлень (lost update) при паралельному записі матчів.
3. **`item`** — каталог ігрових сутностей трьох категорій (`Character`, `Ship`, `Resource`). Заборонено видаляти предмет, який є в інвентарі хоча б одного гравця (`ON DELETE RESTRICT`).
4. **`player_inventory`** — зв'язок **M:N** між `player` та `item` зі складеним первинним ключем `(player_id, item_id)`. Зберігає кількість (`quantity > 0`), опціональний рівень прокачки (`item_level`, `NULL` для ресурсів) та дату отримання. При повному витрачанні ресурсу запис видаляється в транзакції.
5. **`match`** — метадані проведених боїв із прив'язкою до сервера (`server_id`), часом проведення (`match_date`) та тривалістю в секундах (`duration > 0`).
6. **`match_player`** — зв'язок **M:N** між `match` та `player` зі складеним PK `(match_id, player_id)`, який виключає дублювання одного гравця в межах одного матчу. Підтримує каскадний **Hard Delete** матчу (`ON DELETE CASCADE`).

### Відповідність 3НФ
* **1НФ:** усі атрибути атомарні, кожна таблиця має первинний ключ (сурогатний `SERIAL` або складений у таблицях-зв'язках).
* **2НФ:** у таблицях зі складеними ключами (`player_inventory`, `match_player`) усі неключові атрибути (`quantity`, `item_level`, `result`, `score`, `kills`, `deaths`) залежать від повної пари ключів.
* **3НФ:** відсутні транзитивні залежності — дані сервера та характеристики предметів винесені в окремі таблиці `server` і `item`.

---

## Обмеження цілісності (`CHECK`, `UNIQUE`, `FK`)

| Таблиця | Обмеження | Призначення |
| :--- | :--- | :--- |
| `server` | `UNIQUE (name)`, `CHECK (max_capacity > 0)` | Унікальна назва та коректна місткість сервера |
| `player` | `UNIQUE (nickname)`, `UNIQUE (email)`, `CHECK (level > 0)`, `CHECK (rating >= 0)`, `ck_player_version_positive: CHECK (version > 0)` | Унікальність облікових даних і коректні ігрові показники |
| `item` | `UNIQUE (name)`, `CHECK (category IN ('Character', 'Ship', 'Resource'))` | Контроль допустимих категорій предметів |
| `player_inventory` | `CHECK (quantity > 0)`, `CHECK (item_level IS NULL OR item_level >= 0)` | Заборона нульових/від'ємних залишків та від'ємних рівнів |
| `match` | `CHECK (duration > 0)` | Тривалість бою строго більша за 0 |
| `match_player` | `CHECK (result IN ('Victory', 'Defeat', 'Draw'))`, `score/resources_earned/kills/deaths >= 0` | Допустимі результати бою та невід'ємна бойова статистика |

**Політика зовнішніх ключів (`ON UPDATE CASCADE` скрізь):**
* `ON DELETE RESTRICT` — `player.server_id`, `match.server_id`, `player_inventory.item_id` (захист від випадкового видалення використовуваних серверів і предметів).
* `ON DELETE CASCADE` — `match_player.match_id`, `match_player.player_id`, `player_inventory.player_id` (каскадне очищення залежних записів при hard delete).

---

## Індекси та безпечні міграції

Міграції `002` і `003` застосовують zero-downtime практики PostgreSQL: обмеження `ck_player_version_positive` додається з `NOT VALID` (без тривалого блокування таблиці) та валідується окремо (`VALIDATE CONSTRAINT`), а всі індекси створюються з `CREATE INDEX CONCURRENTLY` та `lock_timeout`.

* **`idx_player_active_rating`** (`player (rating DESC) WHERE deleted_at IS NULL`) — частковий індекс для топів активних гравців без вузла `Sort`.
* **`idx_player_server_id`** (`player (server_id)`) — прискорює підрахунок активних гравців на сервері під час реєстрації.
* **`idx_match_server_date`** (`match (server_id, match_date DESC)`) — складений індекс для фільтрації та хронологічної вибірки матчів сервера.
* **`idx_match_player_player_id`** (`match_player (player_id)`) — покриває пошук історії матчів гравця (ліва колонка PK — `match_id`).
* **`idx_player_inventory_item_id`** (`player_inventory (item_id)`) — прискорює аналітику власників конкретного предмета (ліва колонка PK — `player_id`).