from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from src.exceptions import (
    ConflictError,
    InsufficientResourcesError,
    NotFoundError,
    ServerCapacityError,
    ValidationError,
)
from src.services.player_service import PlayerService


# ----------------------------------------------------------------------
# Servers CRUD & constraints
# ----------------------------------------------------------------------


def test_server_crud_and_filtering(db_session) -> None:
    service = PlayerService(db_session)

    eu = service.create_server("EU-Central-1", "Europe", 100)
    na = service.create_server("NA-East-1", "North America", 50)

    assert service.get_server(eu["server_id"])["name"] == "EU-Central-1"
    assert len(service.list_servers()) == 2
    assert [s["name"] for s in service.list_servers(region="Europe")] == ["EU-Central-1"]

    updated = service.update_server(eu["server_id"], max_capacity=150)
    assert updated["max_capacity"] == 150

    with pytest.raises(ConflictError):
        service.create_server("EU-Central-1", "Europe", 200)

    service.delete_server(na["server_id"])
    with pytest.raises(NotFoundError):
        service.get_server(na["server_id"])


def test_server_delete_and_capacity_shrink_protected(db_session) -> None:
    service = PlayerService(db_session)
    srv = service.create_server("EU-Guard", "Europe", 2)

    service.register_player(srv["server_id"], "Captain_1", "c1@example.com")
    service.register_player(srv["server_id"], "Captain_2", "c2@example.com")

    with pytest.raises(ConflictError):
        service.delete_server(srv["server_id"])

    with pytest.raises(ConflictError):
        service.update_server(srv["server_id"], max_capacity=1)


# ----------------------------------------------------------------------
# Items CRUD & constraints
# ----------------------------------------------------------------------


def test_item_crud_and_restrict_delete(db_session) -> None:
    service = PlayerService(db_session)
    srv = service.create_server("EU-Items", "Europe", 10)
    player = service.register_player(srv["server_id"], "Collector", "col@example.com")

    ship = service.create_item("Napoli", "Ship", "Heavy Cruiser")
    steel = service.create_item("Steel_Ingot", "Resource", "Upgrade material")

    assert len(service.list_items(category="Ship")) == 1
    updated = service.update_item(ship["item_id"], characteristics="Cruiser Tier X")
    assert updated["characteristics"] == "Cruiser Tier X"

    service.grant_item_to_player(player["player_id"], ship["item_id"], quantity=1, item_level=10)

    # Не можна видалити предмет, який є в інвентарі (ON DELETE RESTRICT)
    with pytest.raises(ConflictError):
        service.delete_item(ship["item_id"])

    # Невикористаний предмет видаляється без проблем
    service.delete_item(steel["item_id"])
    with pytest.raises(NotFoundError):
        service.get_item(steel["item_id"])


# ----------------------------------------------------------------------
# Players registration, capacity limit, profile update & soft delete
# ----------------------------------------------------------------------


def test_register_player_respects_max_capacity_and_uniqueness(db_session) -> None:
    service = PlayerService(db_session)
    srv = service.create_server("Small-Srv", "Europe", 2)

    p1 = service.register_player(srv["server_id"], "Admiral_1", "a1@example.com")
    p2 = service.register_player(srv["server_id"], "Admiral_2", "a2@example.com")
    assert p1["version"] == 1
    assert p2["deleted_at"] is None

    with pytest.raises(ServerCapacityError):
        service.register_player(srv["server_id"], "Admiral_3", "a3@example.com")

    assert len(service.list_players(server_id=srv["server_id"])) == 2

    # Конфлікт унікальності нікнейму на сервері з вільними місцями
    big_srv = service.create_server("Big-Srv", "Europe", 10)
    with pytest.raises(ConflictError):
        service.register_player(big_srv["server_id"], "Admiral_1", "other@example.com")


def test_soft_delete_hides_player_and_frees_server_slot(db_session) -> None:
    service = PlayerService(db_session)
    srv = service.create_server("Slot-Srv", "Europe", 1)

    p1 = service.register_player(srv["server_id"], "OldCaptain", "old@example.com")
    updated = service.update_player_profile(p1["player_id"], level=12)
    assert updated["level"] == 12
    assert updated["version"] == 2

    deleted = service.soft_delete_player(p1["player_id"])
    assert deleted["deleted_at"] is not None
    assert deleted["version"] == 3

    # За замовчуванням гравець зникає зі списків та пошуку
    with pytest.raises(NotFoundError):
        service.get_player(p1["player_id"])
    assert service.list_players(server_id=srv["server_id"]) == []

    # Але фізично запис збережено в БД
    archived = service.get_player(p1["player_id"], include_deleted=True)
    assert archived["nickname"] == "OldCaptain"

    # Повторне видалення або оновлення профілю видаленого гравця неможливе
    with pytest.raises(NotFoundError):
        service.soft_delete_player(p1["player_id"])
    with pytest.raises(NotFoundError):
        service.update_player_profile(p1["player_id"], level=15)

    # Місце на сервері звільнилось — новий гравець успішно реєструється
    p2 = service.register_player(srv["server_id"], "NewCaptain", "new@example.com")
    assert p2["server_id"] == srv["server_id"]


# ----------------------------------------------------------------------
# Inventory & upgrade transaction (atomicity, zero depletion, rollback)
# ----------------------------------------------------------------------


def test_upgrade_inventory_item_success_and_exact_zero_depletion(db_session) -> None:
    service = PlayerService(db_session)
    srv = service.create_server("EU-Upgrade", "Europe", 10)
    player = service.register_player(srv["server_id"], "Upgrader", "up@example.com")

    ship = service.create_item("Conde", "Ship", "Super Cruiser")
    steel = service.create_item("Steel_Ingot", "Resource", "Rare metal")

    service.grant_item_to_player(player["player_id"], ship["item_id"], quantity=1, item_level=10)
    service.grant_item_to_player(player["player_id"], steel["item_id"], quantity=400)

    # Перша прокачка: формула calculate_upgrade_cost(10, 1) == 300
    res1 = service.upgrade_inventory_item(
        player["player_id"],
        ship["item_id"],
        steel["item_id"],
    )
    assert res1["resource_spent"] == 300
    assert res1["remaining_resource_quantity"] == 100
    assert res1["upgraded_item"]["item_level"] == 11

    # Друга прокачка списує рівно 100 залишку — рядок ресурсу має видалитися (CHECK quantity > 0)
    res2 = service.upgrade_inventory_item(
        player["player_id"],
        ship["item_id"],
        steel["item_id"],
        resource_cost=100,
    )
    assert res2["remaining_resource_quantity"] == 0
    assert res2["upgraded_item"]["item_level"] == 12

    inv = service.get_player_inventory(player["player_id"])
    assert len(inv) == 1
    assert inv[0]["item_id"] == ship["item_id"]
    assert inv[0]["item_level"] == 12


def test_upgrade_rollback_on_insufficient_resources_and_invalid_items(db_session) -> None:
    service = PlayerService(db_session)
    srv = service.create_server("EU-Rollback", "Europe", 10)
    player = service.register_player(srv["server_id"], "LowSteel", "low@example.com")

    ship = service.create_item("Schlieffen", "Ship", "Battleship")
    commander = service.create_item("Admiral_K", "Character", "Fleet Commander")
    steel = service.create_item("Steel_Ingot", "Resource", "Rare metal")

    service.grant_item_to_player(player["player_id"], ship["item_id"], quantity=1, item_level=10)
    service.grant_item_to_player(player["player_id"], commander["item_id"], quantity=1, item_level=5)
    service.grant_item_to_player(player["player_id"], steel["item_id"], quantity=100)

    # Не вистачає ресурсів (100 < 300) — транзакція має повністю відкотитися
    with pytest.raises(InsufficientResourcesError):
        service.upgrade_inventory_item(player["player_id"], ship["item_id"], steel["item_id"])

    # Не можна прокачувати ресурс або платити кораблем
    with pytest.raises(ValidationError):
        service.upgrade_inventory_item(player["player_id"], steel["item_id"], commander["item_id"])
    with pytest.raises(ValidationError):
        service.upgrade_inventory_item(player["player_id"], ship["item_id"], commander["item_id"])

    inv = {row["item_id"]: row for row in service.get_player_inventory(player["player_id"])}
    assert inv[ship["item_id"]]["item_level"] == 10
    assert inv[steel["item_id"]]["quantity"] == 100


# ----------------------------------------------------------------------
# Pessimistic Locking concurrency tests (SELECT ... FOR UPDATE)
# ----------------------------------------------------------------------


def test_pessimistic_lock_prevents_concurrent_double_spend_upgrade(
    db_session, session_factory
) -> None:
    setup_service = PlayerService(db_session)
    srv = setup_service.create_server("EU-Lock-Upgrade", "Europe", 10)
    player = setup_service.register_player(srv["server_id"], "ConcurrentUp", "cu@example.com")
    ship = setup_service.create_item("Des Moines", "Ship", "Heavy Cruiser")
    steel = setup_service.create_item("Steel_Ingot", "Resource", "Upgrade metal")

    setup_service.grant_item_to_player(player["player_id"], ship["item_id"], quantity=1, item_level=10)
    # Ресурсів вистачає рівно на ОДНУ прокачку (300)
    setup_service.grant_item_to_player(player["player_id"], steel["item_id"], quantity=300)

    barrier = threading.Barrier(2)

    def worker() -> str:
        with session_factory() as session:
            svc = PlayerService(session)
            barrier.wait(timeout=5)
            try:
                svc.upgrade_inventory_item(
                    player["player_id"],
                    ship["item_id"],
                    steel["item_id"],
                    resource_cost=300,
                )
                return "ok"
            except InsufficientResourcesError:
                return "insufficient"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: worker(), range(2)))

    assert sorted(outcomes) == ["insufficient", "ok"]

    inv = setup_service.get_player_inventory(player["player_id"])
    assert len(inv) == 1
    assert inv[0]["item_id"] == ship["item_id"]
    assert inv[0]["item_level"] == 11


def test_pessimistic_lock_prevents_server_capacity_overflow(
    db_session, session_factory
) -> None:
    setup_service = PlayerService(db_session)
    srv = setup_service.create_server("EU-Lock-Cap", "Europe", 1)

    barrier = threading.Barrier(2)

    def worker(idx: int) -> str:
        with session_factory() as session:
            svc = PlayerService(session)
            barrier.wait(timeout=5)
            try:
                svc.register_player(
                    srv["server_id"],
                    f"RacePlayer_{idx}",
                    f"race{idx}@example.com",
                )
                return "ok"
            except ServerCapacityError:
                return "full"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(worker, [1, 2]))

    assert sorted(outcomes) == ["full", "ok"]
    assert len(setup_service.list_players(server_id=srv["server_id"])) == 1


# ----------------------------------------------------------------------
# Analytics (Block 2)
# ----------------------------------------------------------------------


def test_analytics_exclude_soft_deleted_players(db_session) -> None:
    service = PlayerService(db_session)
    srv1 = service.create_server("EU-Stats-1", "Europe", 4)
    srv2 = service.create_server("EU-Stats-2", "Europe", 10)

    p1 = service.register_player(srv1["server_id"], "Active_1", "a1@example.com", rating=2000)
    p2 = service.register_player(srv1["server_id"], "Active_2", "a2@example.com", rating=1600)
    p3 = service.register_player(srv1["server_id"], "Deleted_3", "d3@example.com", rating=900)

    ship = service.create_item("Yamato", "Ship", "Battleship")
    steel = service.create_item("Steel_Ingot", "Resource", "Currency")

    service.grant_item_to_player(p1["player_id"], ship["item_id"], quantity=1, item_level=10)
    service.grant_item_to_player(p2["player_id"], ship["item_id"], quantity=1, item_level=12)
    service.grant_item_to_player(p3["player_id"], ship["item_id"], quantity=1, item_level=20)
    service.grant_item_to_player(p1["player_id"], steel["item_id"], quantity=500)
    service.grant_item_to_player(p3["player_id"], steel["item_id"], quantity=999)

    service.soft_delete_player(p3["player_id"])

    load_stats = {row["server_id"]: row for row in service.get_server_load_stats()}
    assert load_stats[srv1["server_id"]]["active_players"] == 2
    assert float(load_stats[srv1["server_id"]]["load_percent"]) == pytest.approx(50.0)
    assert float(load_stats[srv1["server_id"]]["avg_active_rating"]) == pytest.approx(1800.0)
    assert load_stats[srv2["server_id"]]["active_players"] == 0

    ship_stats = service.get_item_popularity_stats(category="Ship")
    assert len(ship_stats) == 1
    assert ship_stats[0]["owners_count"] == 2
    assert ship_stats[0]["total_quantity"] == 2
    assert float(ship_stats[0]["avg_item_level"]) == pytest.approx(11.0)

    all_stats = {row["item_id"]: row for row in service.get_item_popularity_stats()}
    assert all_stats[steel["item_id"]]["owners_count"] == 1
    assert all_stats[steel["item_id"]]["total_quantity"] == 500