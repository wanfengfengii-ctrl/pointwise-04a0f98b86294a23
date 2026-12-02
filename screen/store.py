import json
from dataclasses import asdict, dataclass

from rehearsal_core import Problem, json_text
from release.render import RenderedFrame


@dataclass(frozen=True)
class ShowOrder:
    op_id: str
    scene_id: str
    screen_id: str
    edition_id: int
    position: int
    number: int | None = None

    def check_request(self, request):
        original = (self.scene_id, self.screen_id, self.edition_id, self.position)
        incoming = (request.scene_id, request.screen_id, request.edition_id, request.position)
        if original != incoming:
            raise Problem(409, 'show_number_conflict', '换画号已绑定其他参数')


@dataclass(frozen=True)
class Appearance:
    scene_id: str
    screen_id: str
    number: int
    op_id: str
    edition_id: int
    revision_id: int
    frame: RenderedFrame


def _appearance(row):
    if row is None:
        return None
    return Appearance(
        row['scene_id'], row['screen_id'], row['number'], row['op_id'],
        row['edition_id'], row['revision_id'], RenderedFrame(**json.loads(row['frame'])),
    )


class ScreenStore:
    def __init__(self, database):
        self.database = database
        database.initialize('''
            CREATE TABLE IF NOT EXISTS show_orders (
                op_id TEXT PRIMARY KEY,
                scene_id TEXT NOT NULL REFERENCES scenes(scene_id),
                screen_id TEXT NOT NULL,
                edition_id INTEGER NOT NULL REFERENCES editions(edition_id),
                position TEXT NOT NULL,
                number INTEGER
            );
            CREATE TABLE IF NOT EXISTS appearances (
                scene_id TEXT NOT NULL REFERENCES scenes(scene_id),
                screen_id TEXT NOT NULL,
                number INTEGER NOT NULL,
                op_id TEXT NOT NULL UNIQUE REFERENCES show_orders(op_id),
                edition_id INTEGER NOT NULL REFERENCES editions(edition_id),
                revision_id INTEGER NOT NULL REFERENCES revisions(revision_id),
                frame TEXT NOT NULL,
                PRIMARY KEY(scene_id, screen_id, number)
            );
        ''')

    def register_order(self, request):
        with self.database.write() as db:
            db.execute('''
                INSERT INTO show_orders(op_id, scene_id, screen_id, edition_id, position)
                VALUES (?, ?, ?, ?, ?) ON CONFLICT(op_id) DO NOTHING
            ''', (request.op_id, request.scene_id, request.screen_id, request.edition_id, str(request.position)))
            order = self.read_order(request.op_id, db)
            order.check_request(request)
            return order

    def read_order(self, op_id, connection=None):
        with self.database.read(connection) as db:
            row = db.execute('SELECT * FROM show_orders WHERE op_id = ?', (op_id,)).fetchone()
        if row is None:
            return None
        return ShowOrder(
            row['op_id'], row['scene_id'], row['screen_id'], row['edition_id'],
            int(row['position']), row['number'],
        )

    def commit_appearance(self, order, edition, frame):
        with self.database.write() as db:
            saved = self.read_order(order.op_id, db)
            if saved is None:
                raise Problem(404, 'unknown_show', '换画操作未登记')
            saved.check_request(order)
            if saved.number is not None:
                return self.read_appearance(saved.scene_id, saved.screen_id, saved.number, db)
            current = self.read_current(order.scene_id, order.screen_id, db)
            number = 1 if current is None else current.number + 1
            db.execute('''
                INSERT INTO appearances VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (
                order.scene_id, order.screen_id, number, order.op_id,
                edition.edition_id, edition.revision_id, json_text(asdict(frame)),
            ))
            db.execute('UPDATE show_orders SET number = ? WHERE op_id = ?', (number, order.op_id))
            return Appearance(
                order.scene_id, order.screen_id, number, order.op_id,
                edition.edition_id, edition.revision_id, frame,
            )

    def read_current(self, scene_id, screen_id, connection=None):
        with self.database.read(connection) as db:
            row = db.execute('''
                SELECT * FROM appearances WHERE scene_id = ? AND screen_id = ?
                ORDER BY number DESC LIMIT 1
            ''', (scene_id, screen_id)).fetchone()
        return _appearance(row)

    def read_appearance(self, scene_id, screen_id, number, connection=None):
        with self.database.read(connection) as db:
            row = db.execute('''
                SELECT * FROM appearances WHERE scene_id = ? AND screen_id = ? AND number = ?
            ''', (scene_id, screen_id, number)).fetchone()
        return _appearance(row)

    def list_appearances(self, scene_id, screen_id, connection=None):
        with self.database.read(connection) as db:
            rows = db.execute('''
                SELECT * FROM appearances WHERE scene_id = ? AND screen_id = ? ORDER BY number
            ''', (scene_id, screen_id)).fetchall()
        return [_appearance(row) for row in rows]
