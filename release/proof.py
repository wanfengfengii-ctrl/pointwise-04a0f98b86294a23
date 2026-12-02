from dataclasses import asdict, dataclass
from hashlib import sha256

from rehearsal_core import Problem, json_text
from release.render import RenderedFrame, render_revision


@dataclass(frozen=True)
class Proof:
    revision_id: int
    status: str
    confirmation: str
    frames: dict[str, tuple[RenderedFrame, ...]]


def make_proof(revision):
    frames = render_revision(revision)
    payload = {
        'revision_id': revision.revision_id,
        'frames': {side: [asdict(frame) for frame in items] for side, items in frames.items()},
    }
    confirmation = sha256(json_text(payload).encode('ascii')).hexdigest()
    return Proof(revision.revision_id, 'passed', confirmation, frames)


def validate_confirmation(proof, confirmation):
    if proof is None or proof.status != 'passed' or proof.confirmation != confirmation:
        raise Problem(409, 'proof_not_confirmed', '请先取得并确认本修订的校样')
