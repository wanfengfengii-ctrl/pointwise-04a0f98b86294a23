from capture.intake import read_capture
from rehearsal_core import Problem


def read_shift(shifts, shift_id, *, required=True):
    record = shifts.read(shift_id)
    if record is None and required:
        raise Problem(404, 'unknown_shift', '交班件不存在')
    return record


def read_referenced_capture(shifts, captures, shift_id, capture_id):
    shift = read_shift(shifts, shift_id)
    for reference in shift.contents.captures:
        if reference['capture_id'] == capture_id:
            record = read_capture(captures, capture_id)
            if record.scene_id != shift.scene_id or record.receipt != reference['receipt']:
                raise Problem(409, 'capture_source_mismatch', '签件与封存目录不符')
            return record
    raise Problem(404, 'unreferenced_capture', '封存目录没有该截册')
