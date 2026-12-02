from screen.session import resolve_screen


def read_screen_history(registry, store, scene_id, screen_id, connection=None):
    resolve_screen(registry, scene_id, screen_id, connection)
    return store.list_appearances(scene_id, screen_id, connection)


def find_appearance(registry, store, scene_id, screen_id, number, connection=None):
    resolve_screen(registry, scene_id, screen_id, connection)
    return store.read_appearance(scene_id, screen_id, number, connection)
