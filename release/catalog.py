from rehearsal_core import Problem


def load_edition(store, edition_id, connection=None):
    edition = store.read_edition(edition_id, connection)
    if edition is None:
        raise Problem(404, 'unknown_edition', '定稿不存在')
    return edition


def resolve_edition_cue(store, edition_id, side, position):
    edition = load_edition(store, edition_id)
    for frame in edition.frames[side]:
        if frame.position == position:
            return edition, frame
    raise Problem(404, 'unknown_edition_cue', '定稿在该屏位没有提示')
