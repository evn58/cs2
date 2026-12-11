"""Data models for CS2 demo pipeline."""
from dataclasses import dataclass, asdict
from typing import Optional


@dataclass
class MVPEvent:
    event_id: int
    name: str
    winner: Optional[str] = None
    maps_count: Optional[int] = None
    results_url: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None

    def to_dict(self):
        return asdict(self)
