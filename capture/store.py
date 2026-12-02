import json
from dataclasses import dataclass

from rehearsal_core import Problem, json_text


@dataclass(frozen=True)
class CaptureRecord:
    capture_id: str
    scene_id: str
    left_screen: str
    right_screen: str
    original: dict | None
    receipt: str | None

    @property
    def status(self):
        return 'signed' if self.receipt is not None else 'pending'

    def check_request(self, scene_id, left_screen, right_screen):
        if (self.scene_id, self.left_screen, self.right_screen) != (scene_id, left_screen, right_screen):
            raise Problem(409, 'capture_number_conflict', '截册号已绑定其他参数')

    def as_response(self):
        body = {
            'capture_id': self.capture_id,
            'scene_id': self.scene_id,
            'left_screen': self.left_screen,
            'right_screen': self.right_screen,
            'status': self.status,
        }
        if self.receipt is not None:
            body.update(original=self.original, receipt=self.receipt)
        return body


def _record(row):
    if row is None:
        return None
    original = json.loads(row['original']) if row['original'] is not None else None
    return CaptureRecord(
        row['capture_id'], row['scene_id'], row['left_screen'], row['right_screen'], original, row['receipt'],
    )


class CaptureStore:
    def __init__(self, database):
        self.database = database
        database.initialize('''
            CREATE TABLE IF NOT EXISTS captures (
                capture_id TEXT PRIMARY KEY,
                scene_id TEXT NOT NULL REFERENCES scenes(scene_id),
                left_screen TEXT NOT NULL,
                right_screen TEXT NOT NULL,
                original TEXT,
                receipt TEXT,
                CHECK((original IS NULL) = (receipt IS NULL))
            );
            CREATE INDEX IF NOT EXISTS captures_by_scene ON captures(scene_id, capture_id);
        ''')

    def reserve(self, capture_id, scene_id, left_screen, right_screen):
        with self.database.write() as db:
            db.execute('''
                INSERT INTO captures(capture_id, scene_id, left_screen, right_screen)
                VALUES (?, ?, ?, ?) ON CONFLICT(capture_id) DO NOTHING
            ''', (capture_id, scene_id, left_screen, right_screen))
            record = self.read(capture_id, db)
            record.check_request(scene_id, left_screen, right_screen)
            return record

    def read(self, capture_id, connection=None):
        with self.database.read(connection) as db:
            row = db.execute('SELECT * FROM captures WHERE capture_id = ?', (capture_id,)).fetchone()
        return _record(row)

    def complete(self, capture_id, original, receipt):
        with self.database.write() as db:
            db.execute('''
                UPDATE captures SET original = ?, receipt = ?
                WHERE capture_id = ? AND receipt IS NULL
            ''', (json_text(original), receipt, capture_id))
            record = self.read(capture_id, db)
            if record is None:
                raise Problem(404, 'unknown_capture', '截册不存在')
            return record

    def list_signed(self, scene_id, connection=None):
        with self.database.read(connection) as db:
            rows = db.execute('''
                SELECT * FROM captures WHERE scene_id = ? AND receipt IS NOT NULL ORDER BY capture_id
            ''', (scene_id,)).fetchall()
        return [_record(row) for row in rows]
