from dataclasses import dataclass

from screen.evidence import AppearanceObservation
from screen.store import Appearance


@dataclass(frozen=True)
class ProvenPair:
    left: Appearance
    right: Appearance


def _bound_appearance(observation: AppearanceObservation, scene_id, screen_id):
    if observation.status != 'shown' or observation.appearance is None:
        return None
    expected = (scene_id, screen_id)
    frame = observation.appearance
    if (observation.scene_id, observation.screen_id) != expected:
        return None
    if (frame.scene_id, frame.screen_id) != expected:
        return None
    return frame


def prove_overlap(scene_id, left_screen, right_screen, observe):
    left = _bound_appearance(observe(scene_id, left_screen), scene_id, left_screen)
    if left is None:
        return None
    right = _bound_appearance(observe(scene_id, right_screen), scene_id, right_screen)
    if right is None:
        return None
    left_after = _bound_appearance(observe(scene_id, left_screen), scene_id, left_screen)
    # An appearance number is never reused, so equal boundary numbers cover the middle read.
    if left_after is None or left_after.number != left.number:
        return None
    return ProvenPair(left, right)
