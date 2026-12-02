from dataclasses import asdict, dataclass

from rehearsal_core import Problem
from release.catalog import load_edition
from screen.history import find_appearance, read_screen_history


@dataclass(frozen=True)
class ShiftContents:
    editions: list[dict]
    screens: dict[str, list[dict]]
    captures: list[dict]


def _capture_reference(registry, screen_store, scene, record, connection):
    if (record.left_screen, record.right_screen) != (scene.left, scene.right):
        raise Problem(409, 'capture_source_mismatch', '截册屏号与场次不符')
    reference = {'capture_id': record.capture_id, 'receipt': record.receipt}
    for side, screen_id in (('left', scene.left), ('right', scene.right)):
        original = record.original[side]
        appearance = find_appearance(registry, screen_store, scene.scene_id, screen_id, original['number'], connection)
        if appearance is None or asdict(appearance) != original:
            raise Problem(409, 'capture_source_mismatch', '截册原件无法与屏端实显核对')
        reference[side] = {'screen_id': screen_id, 'number': appearance.number}
    return reference


def assemble_shift(registry, releases, screens, captures, scene_id, connection):
    scene = registry.get_scene(scene_id, connection)
    editions = {}
    frames = {}
    histories = {}
    for side, screen_id in (('left', scene.left), ('right', scene.right)):
        history = read_screen_history(registry, screens, scene_id, screen_id, connection)
        for appearance in history:
            edition_id = appearance.edition_id
            if edition_id not in editions:
                edition = load_edition(releases, edition_id, connection)
                editions[edition_id] = edition.revision_id
                frames[edition_id] = {
                    (frame.side, frame.position): frame
                    for items in edition.frames.values() for frame in items
                }
            expected = frames[edition_id].get((side, appearance.frame.position))
            if appearance.revision_id != editions[edition_id] or appearance.frame != expected:
                raise Problem(409, 'edition_source_mismatch', '实显无法与定稿原帧核对')
        histories[screen_id] = [asdict(appearance) for appearance in history]

    references = [
        _capture_reference(registry, screens, scene, record, connection)
        for record in captures.list_signed(scene_id, connection)
    ]
    return ShiftContents(
        [{'edition_id': key, 'revision_id': editions[key]} for key in sorted(editions)],
        histories,
        references,
    )
