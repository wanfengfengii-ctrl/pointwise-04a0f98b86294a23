from dataclasses import dataclass

from rehearsal_core import Problem, identifier, require_fields


@dataclass(frozen=True)
class Cue:
    position: int
    text: str
    asset_id: str | None
    empty: bool


def parse_cue(raw):
    require_fields(raw, ('position',), ('text', 'asset_id', 'empty'))
    position = raw['position']
    text = raw.get('text', '')
    empty = raw.get('empty', False)
    asset_id = raw.get('asset_id')
    if not isinstance(text, str) or type(empty) is not bool:
        raise Problem(422, 'invalid_cue', '讲词须为文本，empty 须为布尔值')
    if empty:
        if 'text' in raw or 'asset_id' in raw:
            raise Problem(422, 'invalid_empty_cue', '空提示不携带讲词或图卡')
        return Cue(position, '', None, True)
    if asset_id is not None:
        asset_id = identifier(asset_id, 'asset_id')
    if not text.strip() and asset_id is None:
        raise Problem(422, 'invalid_cue', '无讲词和图卡时须明确声明空提示')
    return Cue(position, text, asset_id, False)
