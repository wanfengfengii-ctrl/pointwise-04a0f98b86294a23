import json
from dataclasses import asdict, dataclass

from rehearsal_core import Problem, identifier, json_text, require_fields


@dataclass(frozen=True)
class AssetCard:
    card_id: str
    content: str
    width: int
    height: int


def validate_card(raw):
    require_fields(raw, ('card_id', 'content', 'width', 'height'))
    card_id = identifier(raw['card_id'], 'card_id')
    content = raw['content']
    width, height = raw['width'], raw['height']
    if not isinstance(content, str) or not content.strip():
        raise Problem(422, 'empty_asset_content', f'图卡 {card_id} 缺少内容')
    if any(type(size) is not int or size <= 0 for size in (width, height)):
        raise Problem(422, 'invalid_asset_size', f'图卡 {card_id} 的源尺寸须为正整数')
    return AssetCard(card_id, content, width, height)


class AssetStore:
    def __init__(self, database):
        self.database = database
        database.initialize('''
            CREATE TABLE IF NOT EXISTS assets (
                card_id TEXT PRIMARY KEY,
                body TEXT NOT NULL
            );
        ''')

    def read(self, card_id, connection=None):
        with self.database.read(connection) as db:
            row = db.execute('SELECT body FROM assets WHERE card_id = ?', (card_id,)).fetchone()
        return AssetCard(**json.loads(row['body'])) if row else None

    def insert_batch(self, cards, connection=None):
        unique = {}
        for card in cards:
            previous = unique.setdefault(card.card_id, card)
            if previous != card:
                raise Problem(409, 'asset_conflict', f'批次内图卡 {card.card_id} 有不同内容')

        inserted, reused = [], []
        with self.database.write(connection) as db:
            for card in unique.values():
                existing = self.read(card.card_id, db)
                if existing is None:
                    db.execute('INSERT INTO assets VALUES (?, ?)', (card.card_id, json_text(asdict(card))))
                    inserted.append(card.card_id)
                elif existing == card:
                    reused.append(card.card_id)
                else:
                    raise Problem(409, 'asset_conflict', f'图卡 {card.card_id} 已有不同内容')
        return {'inserted': inserted, 'reused': reused}
