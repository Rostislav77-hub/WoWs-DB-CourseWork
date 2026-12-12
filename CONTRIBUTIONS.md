# Розподіл обов'язків (Contributions)

## Блок 1 — Матчі, транзакції та аналітика (`@Rostislav77-hub`)

**Гілки / PR:** `feature/matches`, `docs/matches-queries`

* **Шар доступу до даних (`src/repositories/match_repository.py`):**
  * CRUD-операції для матчів, фільтрація за сервером/датою та пагінація (`LIMIT / OFFSET`).
  * Каскадний **hard delete** матчу з пов'язаними записами учасників (`match_player`).
  * Оновлення рейтингу гравців із механізмом **optimistic locking** (перевірка та інкремент поля `version`).
  * Аналітичні запити: зведена статистика по серверах через 2 незалежні CTE (захист від fan-out), бойова статистика гравця, історія боїв та рейтинг гравців по серверах із віконними функціями `DENSE_RANK() OVER` і `AVG() OVER`.
* **Бізнес-логіка та транзакції (`src/services/match_service.py`):**
  * Чисті функції валідації (`validate_match_payload`, `validate_pagination`, `calculate_rating_delta`).
  * Атомарна транзакція `record_match` (створення матчу, додавання учасників, перерахунок рейтингу з optimistic lock та повним `rollback` у разі помилки чи конфлікту версій).
* **Тестування:**
  * Інтеграційні тести (`test/integration/test_matches.py`) — 14 тестів із перевіркою транзакцій, відкату, optimistic locking, hard delete та аналітики.
  * Юніт-тести валідації (`test/unit/test_match_validation.py`) — перевірка граничних випадків без підключення до БД.
* **Аналіз продуктивності (`docs/queries.md`):**
  * Профілювання ключових запитів через `EXPLAIN (ANALYZE, BUFFERS)` у PostgreSQL, перевірка роботи індексів `idx_match_player_player_id` та часткового індексу `idx_player_active_rating`.

---

## Блок 2 — Гравці, сервери та інвентар (`@KosFal`)

**Гілки / PR:** `feature/players`

* Шар доступу до даних (`src/repositories/player_repository.py`):
  * CRUD-операції для server, player, item та player_inventory із фільтрацією, пагінацією (LIMIT / OFFSET) і коректною обробкою обмежень UNIQUE та ON DELETE RESTRICT (ConflictError).
  * Механізм soft delete для гравців (deleted_at) із фільтрацією активних акаунтів за замовчуванням і підтримкою include_deleted.
  * Pessimistic locking через SELECT ... FOR UPDATE на сервері та детерміноване блокування рядків інвентарю (ORDER BY pi.item_id ASC FOR UPDATE OF pi) для запобігання deadlock.
  * Аналітичні запити: статистика завантаженості серверів (get_server_load_stats) та популярності предметів серед активних гравців (get_item_popularity_stats).
* Бізнес-логіка та транзакції (`src/services/player_service.py`):
  * Чисті функції валідації та розрахунку вартості прокачки (validate_server_payload, validate_player_payload, validate_item_payload, validate_pagination, calculate_upgrade_cost).
  * Атомарна транзакція register_player із блокуванням рядка сервера (FOR UPDATE), перевіркою ліміту max_capacity (ServerCapacityError) та відкатом при переповненні.
  * Атомарна транзакція upgrade_inventory_item (блокування гравця та інвентарю, списання ресурсів із видаленням запису при залишку 0 для дотримання CHECK (quantity > 0), підвищення item_level і повний rollback у разі нестачі ресурсів).
* Тестування:
  * Інтеграційні тести (test/integration/test_players.py) — 10 тестів із перевіркою CRUD, ON DELETE RESTRICT, ліміту max_capacity, soft delete, транзакції прокачки, аналітики та 2 багатопоточних тестів конкурентного SELECT ... FOR UPDATE.
  * Юніт-тести валідації (test/unit/test_validation.py) — перевірка граничних випадків, нормалізації даних та формули прокачки без підключення до БД.
* Аналіз продуктивності (`docs/queries.md`):
  * Порівняльне профілювання запитів через EXPLAIN (ANALYZE, BUFFERS) на 20 000 синтетичних гравців та записів інвентарю (з індексами та без них) для idx_player_active_rating, idx_player_server_id і idx_player_inventory_item_id.