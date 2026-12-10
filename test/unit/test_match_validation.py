from __future__ import annotations

import pytest

from src.exceptions import ConflictError, ValidationError
from src.services.match_service import (
    calculate_rating_delta,
    validate_match_payload,
    validate_pagination,
)


# ----------------------------------------------------------------------
# calculate_rating_delta
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("result", "expected_delta"),
    [
        ("Victory", 25),
        ("Defeat", -15),
        ("Draw", 5),
    ],
)
def test_calculate_rating_delta_valid(result: str, expected_delta: int) -> None:
    assert calculate_rating_delta(result) == expected_delta


@pytest.mark.parametrize("bad_result", ["", "Win", "victory", "DEFEAT", "Loss"])
def test_calculate_rating_delta_invalid(bad_result: str) -> None:
    with pytest.raises(ValidationError):
        calculate_rating_delta(bad_result)


# ----------------------------------------------------------------------
# validate_pagination
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("limit", "offset"),
    [
        (1, 0),
        (20, 10),
        (100, 0),
        (50, 250),
    ],
)
def test_validate_pagination_valid(limit: int, offset: int) -> None:
    validate_pagination(limit, offset)


def test_validate_pagination_custom_max_limit() -> None:
    validate_pagination(50, 0, max_limit=50)
    with pytest.raises(ValidationError):
        validate_pagination(51, 0, max_limit=50)


@pytest.mark.parametrize("bad_limit", [0, -1, 101, True, False, 10.5, "10"])
def test_validate_pagination_invalid_limit(bad_limit: object) -> None:
    with pytest.raises(ValidationError):
        validate_pagination(bad_limit, 0)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_offset", [-1, -50, True, False, 0.5, "0"])
def test_validate_pagination_invalid_offset(bad_offset: object) -> None:
    with pytest.raises(ValidationError):
        validate_pagination(10, bad_offset)  # type: ignore[arg-type]


# ----------------------------------------------------------------------
# validate_match_payload
# ----------------------------------------------------------------------


def test_validate_match_payload_valid_minimal_and_full() -> None:
    validate_match_payload(
        duration=600,
        participants=[
            {"player_id": 1, "result": "Victory"},
            {
                "player_id": 2,
                "result": "Defeat",
                "score": 0,
                "resources_earned": 0,
                "kills": 0,
                "deaths": 1,
            },
            {
                "player_id": 3,
                "result": "Draw",
                "score": 1850,
                "resources_earned": 900,
                "kills": 2,
                "deaths": 0,
            },
        ],
    )


@pytest.mark.parametrize("bad_duration", [0, -15, True, False, 300.5, "300"])
def test_validate_match_payload_invalid_duration(bad_duration: object) -> None:
    with pytest.raises(ValidationError):
        validate_match_payload(
            duration=bad_duration,  # type: ignore[arg-type]
            participants=[{"player_id": 1, "result": "Victory"}],
        )


def test_validate_match_payload_empty_participants() -> None:
    with pytest.raises(ValidationError):
        validate_match_payload(duration=600, participants=[])


@pytest.mark.parametrize(
    "bad_participant",
    [
        {"result": "Victory"},
        {"player_id": 0, "result": "Victory"},
        {"player_id": -3, "result": "Victory"},
        {"player_id": True, "result": "Victory"},
        {"player_id": "1", "result": "Victory"},
    ],
)
def test_validate_match_payload_invalid_player_id(bad_participant: dict) -> None:
    with pytest.raises(ValidationError):
        validate_match_payload(duration=600, participants=[bad_participant])


def test_validate_match_payload_duplicate_player_raises_conflict() -> None:
    with pytest.raises(ConflictError):
        validate_match_payload(
            duration=600,
            participants=[
                {"player_id": 7, "result": "Victory"},
                {"player_id": 7, "result": "Defeat"},
            ],
        )


@pytest.mark.parametrize("bad_result", [None, "", "Win", "victory"])
def test_validate_match_payload_invalid_result(bad_result: object) -> None:
    with pytest.raises(ValidationError):
        validate_match_payload(
            duration=600,
            participants=[{"player_id": 1, "result": bad_result}],
        )


@pytest.mark.parametrize("field", ["score", "resources_earned", "kills", "deaths"])
@pytest.mark.parametrize("bad_value", [-1, True, False, 1.5, "10"])
def test_validate_match_payload_invalid_numeric_fields(
    field: str, bad_value: object
) -> None:
    with pytest.raises(ValidationError):
        validate_match_payload(
            duration=600,
            participants=[{"player_id": 1, "result": "Victory", field: bad_value}],
        )