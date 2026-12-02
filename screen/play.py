from release.catalog import resolve_edition_cue
from screen.session import resolve_screen
from screen.store import ShowOrder


def execute_show(store, order, edition, frame):
    return store.commit_appearance(order, edition, frame)


def show(registry, releases, store, op_id, scene_id, screen_id, edition_id, position, *, on_registered=None):
    request = ShowOrder(op_id, scene_id, screen_id, edition_id, position)
    order = store.read_order(op_id)
    if order is not None:
        order.check_request(request)
        if order.number is not None:
            return store.read_appearance(scene_id, screen_id, order.number)
    side = resolve_screen(registry, scene_id, screen_id)
    edition, frame = resolve_edition_cue(releases, edition_id, side, position)
    if order is None:
        order = store.register_order(request)
    if order.number is None and on_registered is not None:
        on_registered(order)
    return execute_show(store, order, edition, frame)
