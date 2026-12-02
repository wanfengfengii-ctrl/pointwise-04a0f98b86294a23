"""A two-column display port. Callers supply the writes to perform."""
import json

from rehearsal_core import Problem, identifier, json_text, positive_number, require_fields


FIELDS = ('door', 'state')


def decode_text(text):
    parts = text.split('｜') if isinstance(text, str) else []
    if len(parts) != len(FIELDS):
        raise Problem(400, 'invalid_placard_text', '牌面须为门名｜状态')
    return {field: identifier(value, field) for field, value in zip(FIELDS, parts)}


class PlacardDevice:
    def __init__(self, database):
        self.database = database
        database.initialize('''
            CREATE TABLE IF NOT EXISTS placard_installations (
                scene_id TEXT NOT NULL,
                screen_id TEXT NOT NULL,
                binding TEXT NOT NULL,
                PRIMARY KEY (scene_id, screen_id)
            );
            CREATE TABLE IF NOT EXISTS placard_values (
                scene_id TEXT NOT NULL,
                screen_id TEXT NOT NULL,
                field TEXT NOT NULL,
                value TEXT NOT NULL,
                PRIMARY KEY (scene_id, screen_id, field),
                FOREIGN KEY (scene_id, screen_id) REFERENCES placard_installations
            );
            CREATE TABLE IF NOT EXISTS placard_actions (
                scene_id TEXT NOT NULL,
                screen_id TEXT NOT NULL,
                number INTEGER NOT NULL,
                op_id TEXT NOT NULL,
                record TEXT NOT NULL,
                PRIMARY KEY (scene_id, screen_id, number),
                UNIQUE (scene_id, screen_id, op_id),
                FOREIGN KEY (scene_id, screen_id) REFERENCES placard_installations
            );
        ''')

    def installed(self, scene_id, screen_id, connection=None):
        with self.database.read(connection) as db:
            row = db.execute('SELECT binding FROM placard_installations WHERE scene_id=? AND screen_id=?',
                             (scene_id, screen_id)).fetchone()
        return None if row is None else json.loads(row['binding'])

    def commission(self, binding, initial):
        scene_id, screen_id = binding['scene_id'], binding['screen_id']
        with self.database.write() as db:
            if self.installed(scene_id, screen_id, db) is not None:
                raise Problem(409, 'already_installed', '此处已经装牌')
            db.execute('INSERT INTO placard_installations VALUES (?, ?, ?)',
                       (scene_id, screen_id, json_text(binding)))
            db.executemany('INSERT INTO placard_values VALUES (?, ?, ?, ?)',
                           [(scene_id, screen_id, field, initial[field]) for field in FIELDS])
            return self._append(db, scene_id, screen_id, binding['initial_number'], binding['initial_op_id'],
                                binding['initial_edition_id'], None, initial, [])

    def _append(self, db, scene_id, screen_id, number, op_id, edition_id, base_number, values, changes):
        record = dict(scene_id=scene_id, screen_id=screen_id, number=number, op_id=op_id,
                      edition_id=edition_id, base_number=base_number, values=values, changes=changes)
        db.execute('INSERT INTO placard_actions VALUES (?, ?, ?, ?, ?)',
                   (scene_id, screen_id, number, op_id, json_text(record)))
        return record

    def action(self, scene_id, screen_id, op_id, connection=None):
        with self.database.read(connection) as db:
            row = db.execute('SELECT record FROM placard_actions WHERE scene_id=? AND screen_id=? AND op_id=?',
                             (scene_id, screen_id, op_id)).fetchone()
        return None if row is None else json.loads(row['record'])

    def inspect(self, scene_id, screen_id, connection=None):
        with self.database.read(connection) as db:
            rows = db.execute('SELECT record FROM placard_actions WHERE scene_id=? AND screen_id=? ORDER BY number',
                              (scene_id, screen_id)).fetchall()
        if not rows:
            raise Problem(404, 'unknown_placard', '本站无此牌')
        history = [json.loads(row['record']) for row in rows]
        return {'current': history[-1], 'history': history}

    def apply(self, scene_id, screen_id, op_id, edition_id, base_number, changes, connection=None):
        identifier(op_id, 'op_id')
        positive_number(edition_id, 'edition_id')
        positive_number(base_number, 'base_number')
        if not isinstance(changes, list):
            raise Problem(400, 'invalid_writes', '写入项须为数组')
        seen = set()
        requested = []
        for item in changes:
            require_fields(item, ('field', 'from', 'to'))
            field = identifier(item['field'], 'field')
            if field not in FIELDS or field in seen:
                raise Problem(400, 'invalid_write_field', '写入栏不存在或重复')
            seen.add(field)
            requested.append({'field': field, 'from': identifier(item['from'], 'from'),
                              'to': identifier(item['to'], 'to')})
        with self.database.write(connection) as db:
            if self.action(scene_id, screen_id, op_id, db) is not None:
                raise Problem(409, 'device_op_exists', '装置已有该操作的记录')
            current = self.inspect(scene_id, screen_id, db)['current']
            rows = db.execute('SELECT field, value FROM placard_values WHERE scene_id=? AND screen_id=?',
                              (scene_id, screen_id))
            values = {row['field']: row['value'] for row in rows}
            if current['number'] != base_number or any(values[item['field']] != item['from'] for item in requested):
                raise Problem(409, 'device_mismatch', '任次或栏旧值不符，未执行写入')
            for item in requested:
                db.execute('UPDATE placard_values SET value=? WHERE scene_id=? AND screen_id=? AND field=?',
                           (item['to'], scene_id, screen_id, item['field']))
                values[item['field']] = item['to']
            return self._append(db, scene_id, screen_id, base_number + 1, op_id, edition_id, base_number, values,
                                requested)
