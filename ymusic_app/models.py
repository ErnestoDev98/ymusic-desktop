"""Modelos de datos de YMusic Desktop."""

from __future__ import annotations

from dataclasses import asdict, dataclass


def format_duration(seconds) -> str:
    """Convierte segundos a 'm:ss' o 'h:mm:ss'. Devuelve '—' si no hay dato."""
    try:
        total = int(seconds)
    except (TypeError, ValueError):
        return "—"
    if total <= 0:
        return "—"
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def total_duration_text(durations) -> str:
    """Suma una lista de duraciones (segundos) y la devuelve como 'm:ss' / 'h:mm:ss'."""
    total = 0
    for value in durations or ():
        try:
            total += max(0, int(value or 0))
        except (TypeError, ValueError):
            continue
    if total <= 0:
        return "—"
    return format_duration(total)


@dataclass
class Song:
    id: str
    title: str
    channel: str = ""
    duration: int = 0
    thumbnail: str = ""
    url: str = ""
    local_path: str = ""

    def __post_init__(self) -> None:
        if not self.url and self.id:
            self.url = f"https://www.youtube.com/watch?v={self.id}"
        if not self.thumbnail and self.id and len(self.id) == 11:
            self.thumbnail = f"https://i.ytimg.com/vi/{self.id}/mqdefault.jpg"

    @property
    def is_local(self) -> bool:
        return bool(self.local_path)

    @property
    def duration_text(self) -> str:
        return format_duration(self.duration)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Song":
        if not isinstance(data, dict):
            return cls(id="", title="")
        return cls(
            id=str(data.get("id", "")),
            title=str(data.get("title", "")),
            channel=str(data.get("channel", "")),
            duration=int(data.get("duration") or 0),
            thumbnail=str(data.get("thumbnail", "")),
            url=str(data.get("url", "")),
            local_path=str(data.get("local_path", "")),
        )
