import pytest

from src.exceptions import ValidationError
from src.services.player_service import (
    calculate_upgrade_cost,
    validate_email,
    validate_item_payload,
    validate_nickname,
    validate_pagination,
    validate_player_payload,
    validate_server_payload,
)


def test_validate_pagination_valid() -> None:
    assert validate_pagination(20, 0) == (20, 0)
    assert validate_pagination(200, 15) == (200, 15)


@pytest.mark.parametrize(
    ("limit", "offset"),
    [
        (0, 0),
        (-5, 0),
        (201, 0),
        (True, 0),
        (10, -1),
        (10, False),
    ],
)
def test_validate_pagination_invalid(limit: int, offset: int) -> None:
    with pytest.raises(ValidationError):
        validate_pagination(limit, offset)


def test_validate_server_payload_strips_values() -> None:
    assert validate_server_payload("  EU-Central-1 ", " Europe ", 15000) == (
        "EU-Central-1",
        "Europe",
        15000,
    )


@pytest.mark.parametrize(
    ("name", "region", "capacity"),
    [
        ("", "Europe", 100),
        ("   ", "Europe", 100),
        ("A" * 256, "Europe", 100),
        ("EU-1", "", 100),
        ("EU-1", "R" * 51, 100),
        ("EU-1", "Europe", 0),
        ("EU-1", "Europe", -10),
        ("EU-1", "Europe", True),
    ],
)
def test_validate_server_payload_invalid(
    name: str, region: str, capacity: int
) -> None:
    with pytest.raises(ValidationError):
        validate_server_payload(name, region, capacity)


@pytest.mark.parametrize("nickname", ["Adm", "Rostislav_77", "Sea-Wolf-01"])
def test_validate_nickname_valid(nickname: str) -> None:
    assert validate_nickname(f"  {nickname}  ") == nickname


@pytest.mark.parametrize(
    "nickname",
    ["ab", "A" * 33, "bad nick", "user@name", "кирилиця", ""],
)
def test_validate_nickname_invalid(nickname: str) -> None:
    with pytest.raises(ValidationError):
        validate_nickname(nickname)


def test_validate_email_normalizes_case() -> None:
    assert validate_email("  Admiral.Test@Example.COM ") == "admiral.test@example.com"


@pytest.mark.parametrize("email", ["", "plainaddress", "user@", "@domain.com", "a b@c.com"])
def test_validate_email_invalid(email: str) -> None:
    with pytest.raises(ValidationError):
        validate_email(email)


def test_validate_player_payload_valid() -> None:
    payload = validate_player_payload(
        "  CyberPartner ",
        "Partner@Example.com",
        level=18,
        rating=1560,
    )
    assert payload == {
        "nickname": "CyberPartner",
        "email": "partner@example.com",
        "level": 18,
        "rating": 1560,
    }


@pytest.mark.parametrize(
    ("level", "rating"),
    [(0, 1000), (-1, 1000), (True, 1000), (1, -50), (1, False)],
)
def test_validate_player_payload_invalid_stats(level: int, rating: int) -> None:
    with pytest.raises(ValidationError):
        validate_player_payload("ValidNick", "valid@example.com", level=level, rating=rating)


def test_validate_item_payload_valid() -> None:
    payload = validate_item_payload("  Napoli  ", "Ship", "   ")
    assert payload == {
        "name": "Napoli",
        "category": "Ship",
        "characteristics": None,
    }


@pytest.mark.parametrize(
    ("name", "category"),
    [("", "Ship"), ("Napoli", "Weapon"), ("A" * 256, "Resource")],
)
def test_validate_item_payload_invalid(name: str, category: str) -> None:
    with pytest.raises(ValidationError):
        validate_item_payload(name, category)


def test_calculate_upgrade_cost_valid() -> None:
    assert calculate_upgrade_cost(0, 1) == 50
    assert calculate_upgrade_cost(10, 1) == 300
    assert calculate_upgrade_cost(10, 2) == 625  # 300 + 325


@pytest.mark.parametrize(
    ("current_level", "levels"),
    [(-1, 1), (True, 1), (5, 0), (5, -2), (5, False)],
)
def test_calculate_upgrade_cost_invalid(current_level: int, levels: int) -> None:
    with pytest.raises(ValidationError):
        calculate_upgrade_cost(current_level, levels)