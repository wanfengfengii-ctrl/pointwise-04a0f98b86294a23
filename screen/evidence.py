import sqlite3
from dataclasses import dataclass

from screen.session import resolve_screen
from screen.store import Appearance


@dataclass(frozen=True)
class AppearanceObservation:
    scene_id: str
    screen_id: str
    status: str
    appearance: Appearance | None = None


def view(registry, store, scene_id, screen_id):
    try:
        resolve_screen(registry, scene_id, screen_id)
        if not registry.observations_available(scene_id, screen_id):
            return AppearanceObservation(scene_id, screen_id, 'pending')
        appearance = store.read_current(scene_id, screen_id)
    except sqlite3.OperationalError as error:
        base_code = getattr(error, 'sqlite_errorcode', 0) & 255
        if base_code not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise
        return AppearanceObservation(scene_id, screen_id, 'pending')
    if appearance is None:
        return AppearanceObservation(scene_id, screen_id, 'empty')
    return AppearanceObservation(scene_id, screen_id, 'shown', appearance)
