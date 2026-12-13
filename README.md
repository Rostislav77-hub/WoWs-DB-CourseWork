# WoWs-DB-CourseWork

Курсовий проєкт із баз даних: бекенд-система обліку ігрової статистики, матчів, серверів та інвентарю гравців (PostgreSQL 16, SQLAlchemy 2, Docker Compose, pytest).

## Архітектура та функціонал

Проєкт поділено на два функціональні блоки з чітким розділенням на шари `models` → `repositories` → `services` та покриттям юніт- і інтеграційними тестами:

* **Блок 1 — Матчі, транзакції та аналітика (`src/repositories/match_repository.py`, `src/services/match_service.py`):**
  * CRUD матчів із фільтрацією, пагінацією та каскадним **hard delete** (`match_player`).
  * Атомарна транзакція `record_match` з перерахунком рейтингу гравців і захистом від race condition через **Optimistic Locking** (`version`).
  * Аналітика: зведена статистика по серверах через 2 незалежні CTE (без fan-out), історія боїв гравця та рейтинг по серверах із віконними функціями `DENSE_RANK() OVER` і `AVG() OVER`.
* **Блок 2 — Гравці, сервери та інвентар (`src/repositories/player_repository.py`, `src/services/player_service.py`):**
  * CRUD для `server`, `player`, `item` та `player_inventory` з обробкою обмежень `UNIQUE` і `ON DELETE RESTRICT`.
  * **Soft delete** для гравців (`deleted_at`) із фільтрацією активних акаунтів за замовчуванням та звільненням слотів на сервері.
  * Атомарні транзакції `register_player` (контроль `max_capacity`) та `upgrade_inventory_item` (списання ресурсів, видалення рядка при залишку `0` для дотримання `CHECK (quantity > 0)`) із **Pessimistic Locking** (`SELECT ... FOR UPDATE`) та детермінованим порядком блокування проти deadlock.
  * Аналітика завантаженості серверів і популярності предметів серед активних гравців.

## Структура репозиторію

```text
WoWs-DB-CourseWork/
├── docs/
│   ├── queries.md          # Аналіз планів EXPLAIN (ANALYZE, BUFFERS) для Блоків 1 і 2
│   └── schema.md           # Схема БД (3НФ), ER-діаграма (Mermaid), обмеження та індекси
├── migrations/             # SQL-міграції схеми БД, обмежень, індексів та seed-даних
├── src/
│   ├── models/             # ORM-моделі SQLAlchemy
│   ├── repositories/       # Шар доступу до даних (match_repository, player_repository)
│   └── services/           # Бізнес-логіка, валідація та транзакції
├── test/
│   ├── unit/               # Юніт-тести валідації без підключення до БД
│   └── integration/        # Інтеграційні та багатопоточні тести проти PostgreSQL
├── CONTRIBUTIONS.md        # Розподіл обов'язків та список гілок/PR
├── docker-compose.yml      # Контейнер PostgreSQL 16 (порт 5433 -> 5432)
├── Dockerfile
├── pytest.ini
├── requirements.txt
└── .env.example
```

## Швидкий запуск із нуля

### 1. Налаштування змінних оточення

Скопіюйте шаблон `.env.example` у `.env` (за потреби скоригуйте параметри підключення, порт БД у Docker Compose — `5433`):

```bash
cp .env.example .env
```

### 2. Запуск PostgreSQL у Docker

```bash
docker compose up -d db
docker compose ps
```

### 3. Встановлення залежностей Python

```bash
python -m venv .venv
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# Windows (Git Bash):
source .venv/Scripts/activate
# Linux / macOS:
source .venv/bin/activate

pip install -r requirements.txt
```

### 4. Застосування міграцій

```bash
python -m src.migrate
```

### 5. Запуск тестів

```bash
pytest -v
```

## Документація

* **Схема БД та ER-діаграма:** [`docs/schema.md`](docs/schema.md) — візуальна ER-діаграма (Mermaid), обґрунтування 3НФ, обмеження цілісності та індекси.
* **Плани виконання та індекси:** [`docs/queries.md`](docs/queries.md) — заміри `EXPLAIN (ANALYZE, BUFFERS)`, перевірка `idx_match_player_player_id`, `idx_player_active_rating`, `idx_player_server_id` та `idx_player_inventory_item_id`.
* **Внесок учасників:** [`CONTRIBUTIONS.md`](CONTRIBUTIONS.md) — детальний перелік реалізованих модулів, тестів і гілок кожного учасника.