import json
from tempfile import TemporaryDirectory

from tests.support import LEFT, RIGHT, SCENE, capture_args, publish_proof, revise_and_proof, running, show_args


def main():
    with TemporaryDirectory(prefix='creek-rehearsal-') as directory:
        with running(directory) as (_, api):
            seed = api.expect('/seed', {})
            revision, proof = revise_and_proof(api)
            edition = publish_proof(api, proof)
            left = api.expect('/show', show_args('demo-left', LEFT, edition, 0))
            right = api.expect('/show', show_args('demo-right', RIGHT, edition, 0))
            signed = api.expect('/request_capture', capture_args('demo-capture'))
            args = {'scene_id': SCENE, 'shift_id': 'demo-shift'}
            shift = api.expect('/close_shift', args)
            expected_layout = [[0, 16, 160, 80], [2, 208, 80, 80]]
            layout = [
                [frame['position'], frame['box']['y'], frame['card']['image_box']['width'], frame['card']['image_box']['height']]
                for frame in proof['frames']['left']
            ]
            if layout != expected_layout or edition['frames'] != proof['frames']:
                raise AssertionError('校样像素或固定定稿与样例不符')
            if signed['original'] != {'left': left, 'right': right}:
                raise AssertionError('截册与两屏实显不符')
        with running(directory) as (_, api):
            replay = api.expect('/close_shift', args)
            original = api.expect('/referenced_capture', query={'shift_id': 'demo-shift', 'capture_id': 'demo-capture'})
            if replay != shift or original != signed:
                raise AssertionError('重开后交接件或截册原件改变')
        print(json.dumps({
            'scene': seed['scene'], 'revision_id': revision['revision_id'], 'edition_id': edition['edition_id'],
            'left_proof_layout': layout, 'displays': [left, right], 'capture': original, 'handover': replay,
        }, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
