from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock

from rehearsal_core import Problem, identifier


@dataclass(frozen=True)
class Scene:
    scene_id: str
    left: str
    right: str

    def __post_init__(self):
        identifier(self.scene_id, 'scene_id')
        identifier(self.left, 'left')
        identifier(self.right, 'right')
        if self.left == self.right:
            raise Problem(422, 'duplicate_screen', '场次需要两块不同的屏')


class ScreenRegistry:
    def __init__(self, database):
        self.database = database
        self._suspended = Counter()
        self._availability_lock = Lock()
        database.initialize('''
            CREATE TABLE IF NOT EXISTS scenes (
                scene_id TEXT PRIMARY KEY,
                left_screen TEXT NOT NULL,
                right_screen TEXT NOT NULL,
                CHECK(left_screen <> right_screen)
            );
        ''')

    def get_scene(self, scene_id, connection=None):
        with self.database.read(connection) as db:
            row = db.execute('SELECT * FROM scenes WHERE scene_id = ?', (scene_id,)).fetchone()
        if row is None:
            raise Problem(404, 'unknown_scene', '场次不存在')
        return Scene(row['scene_id'], row['left_screen'], row['right_screen'])

    def seed_scene(self, scene, connection=None):
        with self.database.write(connection) as db:
            db.execute('''
                INSERT INTO scenes VALUES (?, ?, ?)
                ON CONFLICT(scene_id) DO NOTHING
            ''', (scene.scene_id, scene.left, scene.right))
            if self.get_scene(scene.scene_id, db) != scene:
                raise Problem(409, 'scene_conflict', f'场次 {scene.scene_id} 已有不同的屏配置')
        return scene

    @contextmanager
    def suspend_observations(self, scene_id, screen_id):
        resolve_screen(self, scene_id, screen_id)
        key = (scene_id, screen_id)
        with self._availability_lock:
            self._suspended[key] += 1
        try:
            yield
        finally:
            with self._availability_lock:
                self._suspended[key] -= 1
                if self._suspended[key] == 0:
                    del self._suspended[key]

    def observations_available(self, scene_id, screen_id):
        with self._availability_lock:
            return self._suspended[(scene_id, screen_id)] == 0


def resolve_screen(registry, scene_id, screen_id, connection=None):
    scene = registry.get_scene(scene_id, connection)
    if screen_id == scene.left:
        return 'left'
    if screen_id == scene.right:
        return 'right'
    raise Problem(404, 'unknown_screen', '该屏不属于本场次')
