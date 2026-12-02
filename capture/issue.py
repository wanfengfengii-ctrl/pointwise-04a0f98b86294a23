from dataclasses import asdict
from hashlib import sha256

from capture.observations import ProvenPair
from rehearsal_core import Problem, json_text


def make_receipt(record, original):
    payload = {
        'capture_id': record.capture_id,
        'scene_id': record.scene_id,
        'original': original,
    }
    return 'capture-' + sha256(json_text(payload).encode('ascii')).hexdigest()


def issue_capture(store, record, pair: ProvenPair):
    if (pair.left.scene_id, pair.left.screen_id) != (record.scene_id, record.left_screen):
        raise Problem(409, 'evidence_mismatch', '左屏证据与截册原参不符')
    if (pair.right.scene_id, pair.right.screen_id) != (record.scene_id, record.right_screen):
        raise Problem(409, 'evidence_mismatch', '右屏证据与截册原参不符')
    original = {'left': asdict(pair.left), 'right': asdict(pair.right)}
    return store.complete(record.capture_id, original, make_receipt(record, original))
