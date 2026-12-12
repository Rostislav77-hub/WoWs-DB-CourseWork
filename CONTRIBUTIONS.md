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