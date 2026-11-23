"""Read-only availability contract check against a populated Compose database."""

import argparse
from datetime import datetime, timedelta
import json
from urllib.parse import quote

from tests.smoke.http_container_smoke import request


SENSITIVE_FIELDS = {"mac_address", "serial", "mqtt_client_id", "sensor_id"}
STATES = {"libre", "ocupado", "sin_datos"}


def read_json(base_url: str, path: str):
    status, _, body = request(base_url, path)
    if status != 200:
        raise AssertionError(f"GET {path}: HTTP {status}; {body[:300]!r}")
    return json.loads(body)


def check_totals(row: dict, *, free: str, occupied: str, unknown: str):
    assert row["capacidad_total"] == row[free] + row[occupied] + row[unknown]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://api:8000")
    args = parser.parse_args()

    site = None
    offset = 0
    while True:
        page = read_json(args.base_url, f"/api/v1/sedes?limit=100&offset={offset}")
        site = next((item for item in page["items"] if item["capacidad_total"] > 0), None)
        if site is not None:
            break
        offset += len(page["items"])
        if offset >= page["total"]:
            raise RuntimeError(
                "No hay sedes activas con plazas: carga datos de desarrollo antes de verificar disponibilidad."
            )
        assert page["items"], "La paginación de sedes se detuvo antes de completarse."
    check_totals(
        site,
        free="plazas_libres",
        occupied="plazas_ocupadas",
        unknown="plazas_sin_datos",
    )
    site_id = quote(site["id"], safe="")
    zones = read_json(args.base_url, f"/api/v1/sedes/{site_id}/zonas")
    if not zones:
        raise RuntimeError("La sede consultada no tiene zonas; el ensayo es inconcluso.")
    occupancy = read_json(args.base_url, f"/api/v1/sedes/{site_id}/ocupacion")
    assert occupancy["sede_id"] == site["id"]
    check_totals(occupancy, free="libres", occupied="ocupadas", unknown="sin_datos")
    if occupancy["libres"] + occupancy["ocupadas"] == 0:
        assert occupancy["porcentaje_ocupacion"] is None
    else:
        assert 0 <= occupancy["porcentaje_ocupacion"] <= 100

    inspected_spots = 0
    for zone in zones:
        check_totals(
            zone,
            free="plazas_libres",
            occupied="plazas_ocupadas",
            unknown="plazas_sin_datos",
        )
        zone_id = quote(zone["id"], safe="")
        offset = 0
        while True:
            spots = read_json(
                args.base_url,
                f"/api/v1/zonas/{zone_id}/plazas?limit=100&offset={offset}",
            )
            assert spots["limit"] == 100 and spots["offset"] == offset
            for spot in spots["items"]:
                assert spot["estado"] in STATES
                assert not SENSITIVE_FIELDS.intersection(spot)
                if spot["actualizado_en"] is not None:
                    observed = datetime.fromisoformat(spot["actualizado_en"].replace("Z", "+00:00"))
                    assert observed.utcoffset() == timedelta(0)
            inspected_spots += len(spots["items"])
            offset += len(spots["items"])
            if offset >= spots["total"]:
                assert offset == spots["total"]
                break
            assert spots["items"], "La paginación se detuvo antes de completar la zona."

    if inspected_spots == 0:
        raise RuntimeError("No hay plazas en las zonas consultadas; el ensayo es inconcluso.")

    print(json.dumps({
        "site_id": site["id"],
        "zones": len(zones),
        "spots_inspected": inspected_spots,
        "site_capacity": site["capacidad_total"],
        "occupancy_capacity": occupancy["capacidad_total"],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
