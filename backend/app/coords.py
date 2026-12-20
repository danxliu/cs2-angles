"""Coordinate transforms between CS2 world space and 1024x1024 radar space."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


DEFAULT_MAPS_META_PATH = (
    Path(__file__).resolve().parents[2] / "frontend" / "public" / "maps" / "maps_meta.json"
)


@dataclass(frozen=True)
class MapLayer:
    """A single vertical radar layer (e.g. upper/lower on de_nuke)."""

    id: str
    label: str
    image: str
    z_min: float | None = None
    z_max: float | None = None


@dataclass(frozen=True)
class MapOverview:
    """Valve radar overview transform parameters for a CS2 map."""

    name: str
    display_name: str
    pos_x: float
    pos_y: float
    scale: float
    size: int = 1024
    image: str = ""
    layers: list[MapLayer] = field(default_factory=list)
    rotate: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "pos_x": self.pos_x,
            "pos_y": self.pos_y,
            "scale": self.scale,
            "size": self.size,
            "image": self.image,
            "layers": [
                {
                    "id": layer.id,
                    "label": layer.label,
                    "image": layer.image,
                    "z_min": layer.z_min,
                    "z_max": layer.z_max,
                }
                for layer in self.layers
            ],
        }


def load_maps_meta(path: Path | str | None = None) -> dict[str, MapOverview]:
    """Load map overview metadata from maps_meta.json."""
    meta_path = Path(path) if path is not None else DEFAULT_MAPS_META_PATH
    with meta_path.open("r", encoding="utf-8") as f:
        raw = json.load(f)

    result: dict[str, MapOverview] = {}
    for map_name, entry in raw.items():
        layers = [
            MapLayer(
                id=str(layer["id"]),
                label=str(layer["label"]),
                image=str(layer["image"]),
                z_min=float(layer["z_min"]) if layer.get("z_min") is not None else None,
                z_max=float(layer["z_max"]) if layer.get("z_max") is not None else None,
            )
            for layer in entry.get("layers", [])
        ]
        result[map_name] = MapOverview(
            name=str(entry.get("name", map_name)),
            display_name=str(entry.get("display_name", map_name)),
            pos_x=float(entry["pos_x"]),
            pos_y=float(entry["pos_y"]),
            scale=float(entry["scale"]),
            size=int(entry.get("size", 1024)),
            image=str(entry.get("image", "")),
            layers=layers,
            rotate=int(entry.get("rotate", 0)),
        )
    return result


def world_to_radar(x: Any, y: Any, ov: MapOverview) -> tuple[Any, Any]:
    """Convert CS2 world (x, y) coordinates to radar pixel (px, py).

    Works for both Python floats and NumPy arrays.
    """
    px = (x - ov.pos_x) / ov.scale
    py = (ov.pos_y - y) / ov.scale
    return px, py


def radar_to_world(px: Any, py: Any, ov: MapOverview) -> tuple[Any, Any]:
    """Convert radar pixel (px, py) coordinates back to CS2 world (x, y).

    Works for both Python floats and NumPy arrays.
    """
    x = px * ov.scale + ov.pos_x
    y = ov.pos_y - py * ov.scale
    return x, y


def get_layer(z: float, ov: MapOverview) -> str:
    """Determine which vertical radar layer contains world height z."""
    if not ov.layers:
        return "upper"
    if len(ov.layers) == 1:
        return ov.layers[0].id

    for layer in ov.layers:
        z_min, z_max = layer.z_min, layer.z_max
        if z_min is None and z_max is None:
            return layer.id
        if z_min is not None and z_max is None and z >= z_min:
            return layer.id
        if z_min is None and z_max is not None and z < z_max:
            return layer.id
        if z_min is not None and z_max is not None and z_min <= z < z_max:
            return layer.id

    return ov.layers[0].id


def units_to_radar_px(units: Any, ov: MapOverview) -> Any:
    """Convert a distance in CS2 world units to radar pixels."""
    return units / ov.scale
