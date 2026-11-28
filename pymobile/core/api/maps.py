"""Native maps integration: coordinate pins, route launch, and geocoding."""

from __future__ import annotations

from dataclasses import dataclass

from ..bridge import Bridge, get_bridge

__all__ = ["MapCoordinate", "MapMarker", "MapRoute", "Maps"]


@dataclass(frozen=True, slots=True)
class MapCoordinate:
    """A geographic latitude/longitude pair."""

    latitude: float
    longitude: float

    def __post_init__(self) -> None:
        if not -90.0 <= float(self.latitude) <= 90.0:
            raise ValueError(f"latitude out of range [-90, 90]: {self.latitude!r}")
        if not -180.0 <= float(self.longitude) <= 180.0:
            raise ValueError(f"longitude out of range [-180, 180]: {self.longitude!r}")


@dataclass(frozen=True, slots=True)
class MapMarker:
    """A labelled pin to display on a map."""

    coordinate: MapCoordinate
    title: str = ""
    snippet: str = ""


@dataclass(frozen=True, slots=True)
class MapRoute:
    """Navigation route request between two coordinates."""

    origin: MapCoordinate | None
    destination: MapCoordinate
    mode: str = "driving"


_TRAVEL_MODES = frozenset({"driving", "walking", "transit", "bicycling"})


class Maps:
    """Launch native map views, turn-by-turn directions, and coordinate lookups."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()

    def open_location(
        self,
        latitude: float,
        longitude: float,
        *,
        label: str = "",
        zoom: int = 15,
    ) -> bool:
        """Open the native maps app centred on ``(latitude, longitude)``."""
        coord = MapCoordinate(float(latitude), float(longitude))
        if not 1 <= int(zoom) <= 22:
            raise ValueError(f"zoom must be 1..22, got {zoom!r}")
        return bool(
            self._bridge.maps_open_location(
                coord.latitude,
                coord.longitude,
                label=label,
                zoom=int(zoom),
            )
        )

    def open_directions(
        self,
        destination_lat: float,
        destination_lng: float,
        *,
        origin_lat: float | None = None,
        origin_lng: float | None = None,
        mode: str = "driving",
    ) -> bool:
        """Launch turn-by-turn directions to a destination coordinate."""
        if mode not in _TRAVEL_MODES:
            raise ValueError(f"mode must be one of {sorted(_TRAVEL_MODES)}, got {mode!r}")
        dest = MapCoordinate(float(destination_lat), float(destination_lng))
        origin = (
            MapCoordinate(float(origin_lat), float(origin_lng))
            if origin_lat is not None and origin_lng is not None
            else None
        )
        return bool(
            self._bridge.maps_open_directions(
                dest.latitude,
                dest.longitude,
                origin_lat=origin.latitude if origin else None,
                origin_lng=origin.longitude if origin else None,
                mode=mode,
            )
        )

    def geocode(self, address: str) -> MapCoordinate | None:
        """Resolve a street address or place name to a :class:`MapCoordinate`."""
        clean = address.strip()
        if not clean:
            raise ValueError("address must not be empty")
        raw = self._bridge.maps_geocode(clean)
        if not raw:
            return None
        return MapCoordinate(float(raw["latitude"]), float(raw["longitude"]))

    def reverse_geocode(self, latitude: float, longitude: float) -> str:
        """Convert coordinates into a human-readable address string."""
        coord = MapCoordinate(float(latitude), float(longitude))
        return str(self._bridge.maps_reverse_geocode(coord.latitude, coord.longitude) or "")
