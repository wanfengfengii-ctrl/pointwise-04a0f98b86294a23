from dataclasses import dataclass

from editorial.layout import ScreenPosition, slot_box


@dataclass(frozen=True)
class RenderedFrame:
    side: str
    position: int
    empty: bool
    text: str
    box: dict | None
    card: dict | None


def fit_card(width, height, box_width=160, box_height=80):
    if any(type(size) is not int or size <= 0 for size in (width, height, box_width, box_height)):
        raise ValueError('图卡和画框边长须为正整数')
    if width * box_height >= height * box_width:
        return box_width, max(1, height * box_width // width)
    return max(1, width * box_height // height), box_height


def _render_cue(side, entry):
    cue, asset = entry.cue, entry.asset
    if cue.empty:
        return RenderedFrame(side, cue.position, True, '', None, None)
    box = slot_box(ScreenPosition(side, cue.position))
    card = None
    if asset is not None:
        width, height = fit_card(asset.width, asset.height, box['width'], box['height'])
        card = {
            'card_id': asset.card_id,
            'content': asset.content,
            'source_size': {'width': asset.width, 'height': asset.height},
            'image_box': {
                'x': box['x'] + (box['width'] - width) // 2,
                'y': box['y'] + (box['height'] - height) // 2,
                'width': width,
                'height': height,
            },
        }
    return RenderedFrame(side, cue.position, False, cue.text, box, card)


def render_revision(revision):
    return {
        side: tuple(_render_cue(side, entry) for entry in entries)
        for side, entries in revision.screens.items()
    }
