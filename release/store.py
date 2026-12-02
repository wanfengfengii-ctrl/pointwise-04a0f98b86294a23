import json
from dataclasses import asdict, dataclass

from rehearsal_core import json_text
from release.proof import Proof
from release.render import RenderedFrame


@dataclass(frozen=True)
class Edition:
    edition_id: int
    revision_id: int
    frames: dict[str, tuple[RenderedFrame, ...]]


def _read_frames(body):
    return {
        side: tuple(RenderedFrame(**frame) for frame in frames)
        for side, frames in json.loads(body).items()
    }


def _write_frames(frames):
    return json_text({side: [asdict(frame) for frame in items] for side, items in frames.items()})


class ReleaseStore:
    def __init__(self, database):
        self.database = database
        database.initialize('''
            CREATE TABLE IF NOT EXISTS proofs (
                revision_id INTEGER PRIMARY KEY REFERENCES revisions(revision_id),
                status TEXT NOT NULL,
                confirmation TEXT NOT NULL,
                frames TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS editions (
                edition_id INTEGER PRIMARY KEY,
                revision_id INTEGER NOT NULL UNIQUE REFERENCES proofs(revision_id),
                frames TEXT NOT NULL
            );
        ''')

    def save_proof(self, proof):
        with self.database.write() as db:
            db.execute('''
                INSERT INTO proofs VALUES (?, ?, ?, ?)
                ON CONFLICT(revision_id) DO NOTHING
            ''', (proof.revision_id, proof.status, proof.confirmation, _write_frames(proof.frames)))
            return self.read_proof(proof.revision_id, db)

    def read_proof(self, revision_id, connection=None):
        with self.database.read(connection) as db:
            row = db.execute('SELECT * FROM proofs WHERE revision_id = ?', (revision_id,)).fetchone()
        if row is None:
            return None
        return Proof(row['revision_id'], row['status'], row['confirmation'], _read_frames(row['frames']))

    def insert_edition(self, proof):
        with self.database.write() as db:
            db.execute('''
                INSERT INTO editions(revision_id, frames) VALUES (?, ?)
                ON CONFLICT(revision_id) DO NOTHING
            ''', (proof.revision_id, _write_frames(proof.frames)))
            row = db.execute('SELECT * FROM editions WHERE revision_id = ?', (proof.revision_id,)).fetchone()
        return Edition(row['edition_id'], row['revision_id'], _read_frames(row['frames']))

    def read_edition(self, edition_id, connection=None):
        with self.database.read(connection) as db:
            row = db.execute('SELECT * FROM editions WHERE edition_id = ?', (edition_id,)).fetchone()
        if row is None:
            return None
        return Edition(row['edition_id'], row['revision_id'], _read_frames(row['frames']))
