from capture.issue import issue_capture
from capture.observations import prove_overlap
from rehearsal_core import Problem
from screen.evidence import view


def read_capture(store, capture_id):
    record = store.read(capture_id)
    if record is None:
        raise Problem(404, 'unknown_capture', '截册不存在')
    return record


def request_capture(registry, screens, store, capture_id, scene_id, left_screen, right_screen, *, notify=None):
    record = store.read(capture_id)
    if record is None:
        scene = registry.get_scene(scene_id)
        if (left_screen, right_screen) != (scene.left, scene.right):
            raise Problem(422, 'invalid_capture_screens', '请按场次的左右顺序指定两块屏')
        record = store.reserve(capture_id, scene_id, left_screen, right_screen)
    record.check_request(scene_id, left_screen, right_screen)
    if record.status == 'signed':
        return record

    def observe(observed_scene, screen_id):
        observation = view(registry, screens, observed_scene, screen_id)
        if notify is not None:
            appearance = observation.appearance
            notify('capture_observed', {
                'capture_id': capture_id,
                'scene_id': observed_scene,
                'screen_id': screen_id,
                'status': observation.status,
                'number': appearance.number if appearance else None,
            })
        return observation

    pair = prove_overlap(scene_id, left_screen, right_screen, observe)
    if pair is None:
        return read_capture(store, capture_id)
    if notify is not None:
        notify('capture_proven', {
            'capture_id': capture_id,
            'left_number': pair.left.number,
            'right_number': pair.right.number,
        })
    return issue_capture(store, record, pair)
