"""Pure availability calculations shared by API and worker tests."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.schemas.availability import ParkingStatus


@dataclass(frozen=True)
class AvailabilityCounts:
    free: int
    occupied: int
    no_data: int

    @property
    def capacity(self) -> int:
        return self.free + self.occupied + self.no_data

    @property
    def occupancy_percent(self) -> float | None:
        valid = self.free + self.occupied
        if valid == 0:
            return None
        return round(self.occupied / valid * 100, 2)


def effective_status(
    reported_state: str | None,
    observed_at: datetime | None,
    *,
    now: datetime | None = None,
    stale_after: int = 90,
    sensor_active: bool | None = True,
) -> ParkingStatus:
    """Resolve stale or missing observations to ``sin_datos``, never ``libre``."""
    if stale_after < 1:
        raise ValueError("stale_after debe ser positivo")
    if sensor_active is not True:
        return ParkingStatus.NO_DATA
    normalized_state = reported_state.strip().lower() if isinstance(reported_state, str) else None
    if normalized_state not in {ParkingStatus.FREE, ParkingStatus.OCCUPIED} or observed_at is None:
        return ParkingStatus.NO_DATA
    if observed_at.tzinfo is None or observed_at.utcoffset() is None:
        raise ValueError("observed_at debe incluir zona horaria")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now debe incluir zona horaria")
    observed_utc = observed_at.astimezone(timezone.utc)
    current_utc = current.astimezone(timezone.utc)
    if observed_utc > current_utc or current_utc - observed_utc > timedelta(seconds=stale_after):
        return ParkingStatus.NO_DATA
    return ParkingStatus(normalized_state)


def count_statuses(statuses: list[ParkingStatus]) -> AvailabilityCounts:
    return AvailabilityCounts(
        free=sum(state == ParkingStatus.FREE for state in statuses),
        occupied=sum(state == ParkingStatus.OCCUPIED for state in statuses),
        no_data=sum(state == ParkingStatus.NO_DATA for state in statuses),
    )
