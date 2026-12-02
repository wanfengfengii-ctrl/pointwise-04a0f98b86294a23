import json
from dataclasses import asdict, dataclass

from handover.assemble import ShiftContents
from rehearsal_core import Problem, json_text


@dataclass(frozen=True)
class ShiftRecord:
    shift_id: str
    scene_id: str
    contents: ShiftContents

    def check_scene(self, scene_id):
        if self.scene_id != scene_id:
            raise Problem(409, 'shift_number_conflict', '交班号已绑定其他场次')


class ShiftStore:
    def __init__(self, database):
        self.database = database
        database.initialize('''
            CREATE TABLE IF NOT EXISTS shifts (
                shift_id TEXT PRIMARY KEY,
                scene_id TEXT NOT NULL REFERENCES scenes(scene_id),
                contents TEXT NOT NULL
            );
        ''')

    def read(self, shift_id, connection=None):
        with self.database.read(connection) as db:
            row = db.execute('SELECT * FROM shifts WHERE shift_id = ?', (shift_id,)).fetchone()
        if row is None:
            return None
        return ShiftRecord(row['shift_id'], row['scene_id'], ShiftContents(**json.loads(row['contents'])))

    def commit_if_new(self, shift_id, scene_id, assemble):
        with self.database.write() as db:
            existing = self.read(shift_id, db)
            if existing is not None:
                existing.check_scene(scene_id)
                return existing
            contents = assemble(db)
            db.execute('INSERT INTO shifts VALUES (?, ?, ?)', (shift_id, scene_id, json_text(asdict(contents))))
            return ShiftRecord(shift_id, scene_id, contents)
