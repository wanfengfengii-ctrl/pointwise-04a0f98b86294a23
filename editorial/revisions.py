import json
from dataclasses import asdict, dataclass

from editorial.assets import AssetCard
from editorial.cues import Cue
from editorial.layout import arrange_cues
from rehearsal_core import Problem, json_text


@dataclass(frozen=True)
class ResolvedCue:
    cue: Cue
    asset: AssetCard | None


@dataclass(frozen=True)
class Revision:
    revision_id: int
    screens: dict[str, tuple[ResolvedCue, ...]]


class RevisionStore:
    def __init__(self, database):
        self.database = database
        database.initialize('''
            CREATE TABLE IF NOT EXISTS revisions (
                revision_id INTEGER PRIMARY KEY,
                screens TEXT NOT NULL
            );
        ''')

    def read(self, revision_id):
        with self.database.read() as db:
            row = db.execute('SELECT screens FROM revisions WHERE revision_id = ?', (revision_id,)).fetchone()
        if row is None:
            raise Problem(404, 'unknown_revision', '修订不存在')
        screens = {}
        for side, entries in json.loads(row['screens']).items():
            screens[side] = tuple(
                ResolvedCue(Cue(**entry['cue']), AssetCard(**entry['asset']) if entry['asset'] else None)
                for entry in entries
            )
        return Revision(revision_id, screens)

    def append(self, screens):
        body = {side: [asdict(entry) for entry in entries] for side, entries in screens.items()}
        with self.database.write() as db:
            revision_id = db.execute('INSERT INTO revisions(screens) VALUES (?)', (json_text(body),)).lastrowid
        return Revision(revision_id, screens)


def revise(assets, revisions, raw_screens):
    resolved = {}
    for side, cues in arrange_cues(raw_screens).items():
        entries = []
        for cue in cues:
            asset = None
            if cue.asset_id is not None:
                asset = assets.read(cue.asset_id)
                if asset is None:
                    raise Problem(422, 'unknown_asset', f'图卡 {cue.asset_id} 不存在')
            entries.append(ResolvedCue(cue, asset))
        resolved[side] = tuple(entries)
    return revisions.append(resolved)
