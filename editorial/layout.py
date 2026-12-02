from dataclasses import dataclass

from editorial.cues import parse_cue
from rehearsal_core import Problem, require_fields


SCREEN_SIDES = ('left', 'right')


def position_number(value):
    if type(value) is not int or value < 0:
        raise Problem(422, 'invalid_position', '屏位须为从零起算的整数')
    return value


@dataclass(frozen=True)
class ScreenPosition:
    side: str
    index: int

    def __post_init__(self):
        if self.side not in SCREEN_SIDES:
            raise Problem(422, 'invalid_side', '无此屏位方向')
        position_number(self.index)


def arrange_cues(screens):
    require_fields(screens, SCREEN_SIDES)
    arranged = {}
    for side in SCREEN_SIDES:
        if not isinstance(screens[side], list):
            raise Problem(422, 'invalid_screen_cues', f'{side} 屏提示须为数组')
        by_position = {}
        for entry in screens[side]:
            cue = parse_cue(entry)
            position = ScreenPosition(side, cue.position)
            if position.index in by_position:
                raise Problem(422, 'duplicate_position', f'{side} 屏位置 {position.index} 重复')
            by_position[position.index] = cue
        arranged[side] = tuple(by_position[index] for index in sorted(by_position))
    return arranged


def slot_box(position):
    return {'x': 16, 'y': 16 + 96 * position.index, 'width': 160, 'height': 80}
