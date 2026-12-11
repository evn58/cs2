"""Map radar calibration and world-to-radar coordinate conversion."""
import math
from typing import Dict, Optional, Tuple

# Official radar parameters per map (keyed by short map name, without "de_").
# Formula:
#   radar_x = (world_x - pos_x) / (scale * 1024.0)
#   radar_y = (pos_y - world_y) / (scale * 1024.0)
MAP_RADAR_CALIBRATION: Dict[str, Dict[str, float]] = {
    "anubis": {"pos_x": -2796.0, "pos_y": 3328.0, "scale": 5.22},
    "ancient": {"pos_x": -2953.0, "pos_y": 2164.0, "scale": 5.0},
    "inferno": {"pos_x": -2087.0, "pos_y": 3870.0, "scale": 4.9},
    "mirage": {"pos_x": -3230.0, "pos_y": 1713.0, "scale": 5.0},
    "nuke": {"pos_x": -3453.0, "pos_y": 2887.0, "scale": 7.0},
    "vertigo": {"pos_x": -3168.0, "pos_y": 1762.0, "scale": 4.0},
    "dust2": {"pos_x": -2476.0, "pos_y": 3239.0, "scale": 4.4},
    "overpass": {"pos_x": -4820.0, "pos_y": 3540.0, "scale": 5.2},
    "train": {"pos_x": -2308.0, "pos_y": 2078.0, "scale": 4.082077},
    "cache": {"pos_x": -2000.0, "pos_y": 3250.0, "scale": 5.5},
}

ALL_MAPS = ["mirage", "inferno", "nuke", "ancient", "anubis", "dust2", "vertigo", "overpass", "train", "cache"]


def short_map_name(map_name: str) -> str:
    """'de_Mirage' / 'Mirage' -> 'mirage'."""
    name = map_name.lower().replace(" ", "_")
    return name[3:] if name.startswith("de_") else name


def _to_radar(x: Optional[float], y: Optional[float], map_name: str) -> Tuple[Optional[float], Optional[float]]:
    """Unrounded radar coordinates, or (None, None) for a missing value or unknown map."""
    try:
        fx, fy = float(x), float(y)
    except (TypeError, ValueError):  # None, pandas NA, non-numeric
        return None, None
    cal = MAP_RADAR_CALIBRATION.get(short_map_name(map_name))
    if not cal or math.isnan(fx) or math.isnan(fy):
        return None, None
    scale = cal["scale"] * 1024.0
    return (fx - cal["pos_x"]) / scale, (cal["pos_y"] - fy) / scale


def normalize_radar_coords(
    x: Optional[float], y: Optional[float], map_name: str
) -> Tuple[Optional[float], Optional[float]]:
    """World coordinates -> radar coordinates, rounded to 5 places (may fall outside [0, 1])."""
    rx, ry = _to_radar(x, y, map_name)
    if rx is None:
        return None, None
    return round(rx, 5), round(ry, 5)


def radar_coords_in_bounds(
    x: Optional[float], y: Optional[float], map_name: str
) -> Tuple[Optional[float], Optional[float]]:
    """Like normalize_radar_coords, but rounds to 4 places and drops points outside [0, 1]."""
    rx, ry = _to_radar(x, y, map_name)
    if rx is None or not (0.0 <= rx <= 1.0 and 0.0 <= ry <= 1.0):
        return None, None
    return round(rx, 4), round(ry, 4)
