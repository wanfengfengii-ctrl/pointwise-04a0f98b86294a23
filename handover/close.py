from handover.assemble import assemble_shift
from handover.retrieve import read_shift


def close_shift(registry, releases, screens, captures, shifts, scene_id, shift_id):
    existing = read_shift(shifts, shift_id, required=False)
    if existing is not None:
        existing.check_scene(scene_id)
        return existing
    registry.get_scene(scene_id)

    def assemble(connection):
        return assemble_shift(registry, releases, screens, captures, scene_id, connection)

    return shifts.commit_if_new(shift_id, scene_id, assemble)
