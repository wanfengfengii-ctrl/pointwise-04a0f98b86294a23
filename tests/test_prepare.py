from tests.support import (
    LEFT, RIGHT, SCENE, RehearsalTest, capture_args, publish_proof, revise_and_proof,
    sample_cues, scenario, show_args,
)


class PrepareTests(RehearsalTest):
    def test_issue_freezes_proof(self):
        _, proof = revise_and_proof(self.api)
        edition = publish_proof(self.api, proof)
        self.assertEqual('passed', proof['status'])
        self.assertEqual(proof['frames'], edition['frames'])

        changed = sample_cues()
        changed['left'][1]['text'] = '新讲词'
        _, new_proof = revise_and_proof(self.api, changed)
        self.assertNotEqual(proof['confirmation'], new_proof['confirmation'])
        self.assertEqual('新讲词', new_proof['frames']['left'][0]['text'])
        self.assertEqual(edition, self.api.expect('/edition', query={'edition_id': edition['edition_id']}))
        self.assertEqual(edition, publish_proof(self.api, proof))
        self.assertEqual('甲', self.show('use-old-edition', LEFT, edition, 0)['frame']['text'])

    def test_layout_order_and_integer_fitting(self):
        cues = sample_cues()
        _, proof = revise_and_proof(self.api, cues)
        edition = publish_proof(self.api, proof)

        def layout(frames):
            return [[frame['position'], frame['box']['y'], frame['card']['card_id'],
                     frame['card']['image_box']['width'], frame['card']['image_box']['height']]
                    for frame in frames]

        expected = {
            'left': [[0, 16, 'fern', 160, 80], [2, 208, 'crystal', 80, 80]],
            'right': [[0, 16, 'crystal', 80, 80], [1, 112, 'fern', 160, 80]],
        }
        actual = {side: layout(frames) for side, frames in proof['frames'].items()}
        issued = {side: layout(frames) for side, frames in edition['frames'].items()}
        self.assertEqual(expected, actual)
        self.assertEqual(proof['frames'], edition['frames'])
        self.assertEqual(expected, issued)
        self.assertEqual(56, proof['frames']['right'][0]['card']['image_box']['x'])
        scenario(
            'v1.layout_order', inputs=cues, expected=expected, actual=actual,
            downstream_expected=expected, downstream_actual=issued,
            code_paths=['editorial/layout.py', 'release/render.py', 'release/issue.py'],
            oracle='手算槽位上沿及 2:1、1:1 源图在 160×80 卡框内的尺寸，逐屏比较定稿。',
        )

    def test_empty_frame_and_empty_screen(self):
        cues = {'left': [{'position': 3, 'empty': True}], 'right': []}
        _, proof = revise_and_proof(self.api, cues)
        expected = {'side': 'left', 'position': 3, 'empty': True, 'text': '', 'box': None, 'card': None}
        self.assertEqual({'left': [expected], 'right': []}, proof['frames'])
        edition = publish_proof(self.api, proof)
        self.assertEqual(expected, self.show('show-empty', LEFT, edition, 3)['frame'])
        self.assertEqual('empty', self.view(RIGHT)['status'])
        rejected = self.api.expect('/show', show_args('no-cue', RIGHT, edition, 3), status=404)
        self.assertEqual('unknown_edition_cue', rejected['error'])

    def test_fit_rounds_down_and_keeps_one_pixel(self):
        cards = [
            {'card_id': 'sliver', 'content': '窄边', 'width': 1, 'height': 1000},
            {'card_id': 'tilt', 'content': '斜面', 'width': 107, 'height': 120},
        ]
        self.api.expect('/assets', {'cards': cards})
        cues = {'left': [{'position': 0, 'asset_id': 'sliver'}, {'position': 1, 'asset_id': 'tilt'}], 'right': []}
        _, proof = revise_and_proof(self.api, cues)
        widths = [frame['card']['image_box']['width'] for frame in proof['frames']['left']]
        self.assertEqual([1, 71], widths)

    def test_invalid_asset_rejected(self):
        edition = self.edition()
        bad = sample_cues()
        bad['left'][0]['asset_id'] = 'missing'
        result = self.api.expect('/revise', bad, status=422)
        self.assertEqual('unknown_asset', result['error'])
        missing = self.api.expect('/proof', {'revision_id': edition['revision_id'] + 1}, status=404)
        self.assertEqual('unknown_revision', missing['error'])
        self.assertEqual(edition, self.api.expect('/edition', query={'edition_id': edition['edition_id']}))
        self.assertEqual('甲', self.show('use-after-bad-reference', LEFT, edition, 0)['frame']['text'])

    def test_invalid_position_and_unconfirmed_proof(self):
        for position, code in [(-1, 'invalid_position'), (True, 'invalid_position'), (0, 'duplicate_position')]:
            with self.subTest(position=position, error=code):
                cues = sample_cues()
                cues['left'][0]['position'] = position
                self.assertEqual(code, self.api.expect('/revise', cues, status=422)['error'])
        revision = self.api.expect('/revise', sample_cues())
        request = {'revision_id': revision['revision_id'], 'confirmation': 'unconfirmed'}
        self.assertEqual('proof_not_confirmed', self.api.expect('/publish', request, status=409)['error'])
        proof = self.api.expect('/proof', {'revision_id': revision['revision_id']})
        self.assertEqual('proof_not_confirmed', self.api.expect('/publish', request, status=409)['error'])
        self.assertEqual('unknown_edition', self.api.expect('/edition', query={'edition_id': 1}, status=404)['error'])
        self.assertEqual(proof['frames'], publish_proof(self.api, proof)['frames'])

    def test_seed_repeat_preserves_user_work_on_reopen(self):
        user_card = {'card_id': 'visitor-card', 'content': '值班补充', 'width': 30, 'height': 40}
        self.api.expect('/assets', {'cards': [user_card]})
        cues = sample_cues()
        cues['left'][1]['asset_id'] = user_card['card_id']
        revision, proof = revise_and_proof(self.api, cues)
        edition = publish_proof(self.api, proof)
        left = self.show('custom-left', LEFT, edition, 0)
        right = self.show('custom-right', RIGHT, edition, 0)
        capture = self.api.expect('/request_capture', capture_args('custom-capture'))
        with self.app.registry.suspend_observations(SCENE, RIGHT):
            pending = self.api.expect('/request_capture', capture_args('pending-seed-replay'), status=202)
        shift_request = {'scene_id': SCENE, 'shift_id': 'custom-shift'}
        shift = self.api.expect('/close_shift', shift_request)
        self.reopen()

        reseed = self.api.expect('/seed', {})
        self.assertEqual([], reseed['assets']['inserted'])
        self.assertEqual(['fern', 'crystal'], reseed['assets']['reused'])
        self.assertEqual(user_card, self.api.expect('/assets', query={'asset_id': user_card['card_id']}))
        self.assertEqual(proof, self.api.expect('/proof', {'revision_id': revision['revision_id']}))
        self.assertEqual(edition, self.api.expect('/edition', query={'edition_id': edition['edition_id']}))
        self.assertEqual(left, self.view(LEFT)['appearance'])
        self.assertEqual(right, self.view(RIGHT)['appearance'])
        self.assertEqual(capture, self.api.expect('/read_capture', query={'capture_id': 'custom-capture'}))
        self.assertEqual(pending, self.api.expect('/read_capture', query={'capture_id': 'pending-seed-replay'}, status=202))
        self.assertEqual(shift, self.api.expect('/close_shift', shift_request))
        self.assertEqual(2, self.show('after-seed', LEFT, edition, 0)['number'])


class ImportTests(RehearsalTest):
    seed_on_start = False

    def test_import_validation_and_seed_conflict_are_atomic(self):
        candidate = {'card_id': 'user', 'content': '用户样例', 'width': 10, 'height': 12}
        invalid = dict(candidate, card_id='invalid', width=0)
        result = self.api.expect('/assets', {'cards': [candidate, invalid]}, status=422)
        self.assertEqual('invalid_asset_size', result['error'])
        self.api.expect('/assets', query={'asset_id': 'user'}, status=404)
        conflicting = dict(candidate, card_id='crystal')
        self.api.expect('/assets', {'cards': [conflicting]})
        self.assertEqual('asset_conflict', self.api.expect('/seed', {}, status=409)['error'])
        self.api.expect('/assets', query={'asset_id': 'fern'}, status=404)
        self.assertEqual(conflicting, self.api.expect('/assets', query={'asset_id': 'crystal'}))
        self.assertEqual('unknown_scene', self.view(LEFT, status=404)['error'])

    def test_seed_scene_conflict_rolls_back_sample_assets(self):
        from screen.session import Scene

        original = Scene(SCENE, 'own-left', 'own-right')
        self.app.registry.seed_scene(original)
        self.assertEqual('scene_conflict', self.api.expect('/seed', {}, status=409)['error'])
        self.api.expect('/assets', query={'asset_id': 'fern'}, status=404)
        self.assertEqual(original, self.app.registry.get_scene(SCENE))
