from release.proof import make_proof, validate_confirmation


def proof_revision(revisions, releases, revision_id):
    existing = releases.read_proof(revision_id)
    if existing is not None:
        return existing
    return releases.save_proof(make_proof(revisions.read(revision_id)))


def publish(revisions, releases, revision_id, confirmation):
    revisions.read(revision_id)
    proof = releases.read_proof(revision_id)
    validate_confirmation(proof, confirmation)
    return releases.insert_edition(proof)
