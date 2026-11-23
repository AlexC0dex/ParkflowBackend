from datetime import datetime, timedelta, timezone

import pytest

from app.schemas.availability import ParkingStatus
from app.schemas.availability import ParkingSpotAvailability
from app.services.availability import count_statuses, effective_status


FIXED_NOW = datetime(2026, 11, 22, 19, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("state", "age", "expected"),
    [
        ("libre", 90, ParkingStatus.FREE),
        ("ocupado", 90, ParkingStatus.OCCUPIED),
        ("LIBRE", 90, ParkingStatus.FREE),
        ("libre", 91, ParkingStatus.NO_DATA),
        (None, 0, ParkingStatus.NO_DATA),
        ("invalid", 0, ParkingStatus.NO_DATA),
    ],
)
def test_freshness_boundary(state, age, expected):
    observed = FIXED_NOW - timedelta(seconds=age) if age else FIXED_NOW
    assert effective_status(state, observed, now=FIXED_NOW) == expected


def test_missing_observation_never_becomes_free():
    assert effective_status("libre", None, now=FIXED_NOW) == ParkingStatus.NO_DATA


@pytest.mark.parametrize("sensor_active", [False, None])
def test_inactive_or_unknown_sensor_never_advertises_free(sensor_active):
    assert effective_status(
        "libre",
        FIXED_NOW,
        now=FIXED_NOW,
        sensor_active=sensor_active,
    ) == ParkingStatus.NO_DATA


def test_future_timestamp_is_not_advertised_as_current_availability():
    assert effective_status(
        "libre", FIXED_NOW + timedelta(seconds=1), now=FIXED_NOW
    ) == ParkingStatus.NO_DATA


def test_occupancy_denominator_excludes_no_data_and_rounds_to_two_places():
    counts = count_statuses([
        ParkingStatus.FREE,
        ParkingStatus.OCCUPIED,
        ParkingStatus.OCCUPIED,
        ParkingStatus.NO_DATA,
    ])
    assert (counts.free, counts.occupied, counts.no_data, counts.capacity) == (1, 2, 1, 4)
    assert counts.occupancy_percent == 66.67


def test_occupancy_is_null_when_no_fresh_observations_exist():
    counts = count_statuses([ParkingStatus.NO_DATA])
    assert counts.occupancy_percent is None


def test_freshness_rejects_naive_clock_values():
    with pytest.raises(ValueError, match="zona horaria"):
        effective_status("libre", FIXED_NOW.replace(tzinfo=None), now=FIXED_NOW)


def test_public_timestamp_is_normalized_to_utc_and_naive_value_rejected():
    spot = ParkingSpotAvailability(
        id="1", codigo="A1", estado="libre",
        actualizado_en="2026-11-22T19:00:00-05:00",
    )
    assert spot.actualizado_en == datetime(2026, 11, 23, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="zona horaria"):
        ParkingSpotAvailability(
            id="1", codigo="A1", estado="libre", actualizado_en="2026-11-22T19:00:00"
        )
