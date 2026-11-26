"""Repository ports shared by PostgreSQL adapters and application services.

The adapters reflect the inspected schema and validate the additive fields
before use. Implementations honor the atomicity contracts below.
"""

from datetime import datetime
from typing import Protocol

from app.schemas.availability import (
    OccupancySummary,
    Page,
    ParkingSpotAvailability,
    SiteAvailability,
    ZoneAvailability,
)
from app.schemas.telemetry import TelemetryMessage


class AvailabilityReadRepository(Protocol):
    """Queries are expected to use the writer for immediate consistency."""

    async def list_active_sites(self, *, limit: int, offset: int, client_id: str | None = None) -> Page[SiteAvailability]: ...

    async def site_zones(self, site_id: str) -> list[ZoneAvailability] | None:
        """Return None if site is missing; empty list if it has no zones."""
        ...

    async def zone_spots(
        self,
        zone_id: str,
        *,
        state: str | None,
        limit: int,
        offset: int,
    ) -> Page[ParkingSpotAvailability] | None:
        """Return None for an unknown zone."""
        ...

    async def site_occupancy(self, site_id: str) -> OccupancySummary | None: ...


class TelemetryWriteRepository(Protocol):
    """Atomic persistence boundary for event history and current spot state."""

    def persist_event_idempotently(self, message: TelemetryMessage, *, received_at: datetime) -> bool:
        """Atomically validate DB identity, deduplicate, record, and update state.

        Return True for a newly recorded event and False for an idempotent
        duplicate. Older events may be recorded but must not replace current
        state. Implementations must commit event and state changes together.
        """
        ...


class AdminUserRepository(Protocol):
    """Credential/access port; concrete SQL mapping depends on live schema."""

    async def get_active_user_by_email(self, email: str) -> dict[str, object] | None: ...

    async def site_client_id(self, site_id: str) -> str | None: ...

    async def zone_client_id(self, zone_id: str) -> str | None: ...

    async def count_site_events_since(self, *, site_id: str, since: datetime) -> int: ...
