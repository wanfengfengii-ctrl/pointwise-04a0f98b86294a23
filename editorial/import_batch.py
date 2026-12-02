import json

from editorial.assets import validate_card
from rehearsal_core import Problem


def import_assets(store, raw_cards, connection=None):
    if not isinstance(raw_cards, list):
        raise Problem(400, 'invalid_asset_batch', 'cards 须为数组')
    cards = [validate_card(raw) for raw in raw_cards]
    return store.insert_batch(cards, connection)


def seed_sample_assets(store, sample_path, connection=None):
    with sample_path.open(encoding='utf-8') as source:
        raw_cards = json.load(source)
    return import_assets(store, raw_cards, connection)
