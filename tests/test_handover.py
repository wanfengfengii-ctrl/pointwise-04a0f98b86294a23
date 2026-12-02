from tests.support import LEFT, RIGHT, SCENE, RehearsalTest, capture_args, sample_cues, scenario


class HandoverTests(RehearsalTest):
    def test_handover_excludes_pending(self):
        first_left, right = self.start_pair()
        changed = sample_cues()
        changed['left'][1]['text'] = '叶脉补充讲解'
        used = self.edition(changed)
        later_left = self.show('new-edition-left', LEFT, used, 0)
        never_shown = self.edition({'left': [{'position': 1, 'text': '尚未讲解'}], 'right': []})

        capture = self.api.expect('/request_capture', capture_args('signed'))
        self.assertEqual(capture, self.api.expect('/request_capture', capture_args('signed')))
        with self.app.registry.suspend_observations(SCENE, RIGHT):
            pending = self.api.expect('/request_capture', capture_args('pending'), status=202)
        self.assertEqual('pending', pending['status'])
        params = {'scene_id': SCENE, 'shift_id': 'morning'}
        shift = self.api.expect('/close_shift', params)
        contents = shift['contents']
        editions = [
            {'edition_id': edition['edition_id'], 'revision_id': edition['revision_id']}
            for edition in (self.original_edition, used)
        ]
        expected_reference = {
            'capture_id': 'signed', 'receipt': capture['receipt'],
            'left': {'screen_id': LEFT, 'number': 2}, 'right': {'screen_id': RIGHT, 'number': 1},
        }
        self.assertEqual(editions, contents['editions'])
        self.assertNotIn(never_shown['edition_id'], [entry['edition_id'] for entry in contents['editions']])
        self.assertEqual({LEFT: [first_left, later_left], RIGHT: [right]}, contents['screens'])
        self.assertEqual([expected_reference], contents['captures'])
        result = self.api.expect('/referenced_capture', query={'shift_id': 'morning', 'capture_id': 'signed'})
        self.assertEqual(capture, result)
        self.assertEqual({'left': later_left, 'right': right}, result['original'])

        later = self.api.expect('/request_capture', capture_args('pending'))
        self.assertEqual('signed', later['status'])
        self.show('post-seal', LEFT, never_shown, 1)
        self.reopen()
        replay = self.api.expect('/read_shift', query={'shift_id': 'morning'})
        self.assertEqual(shift, replay)
        self.assertEqual(shift, self.api.expect('/close_shift', params))
        self.assertEqual('unreferenced_capture', self.api.expect(
            '/referenced_capture', query={'shift_id': 'morning', 'capture_id': 'pending'}, status=404,
        )['error'])
        self.assertEqual('shift_number_conflict', self.api.expect('/close_shift', dict(params, scene_id='other'), status=409)['error'])
        self.assertEqual('unknown_scene', self.api.expect('/close_shift', {'scene_id': 'other', 'shift_id': 'new'}, status=404)['error'])
        self.assertEqual('unknown_shift', self.api.expect('/read_shift', query={'shift_id': 'new'}, status=404)['error'])
        scenario(
            'v8.pending_later_signed', inputs={'signed_at_close': [capture['capture_id']], 'pending_at_close': [pending['capture_id']]},
            expected=['signed'], actual=[ref['capture_id'] for ref in contents['captures']],
            downstream_expected=['signed'], downstream_actual=[ref['capture_id'] for ref in replay['contents']['captures']],
            code_paths=['capture/store.py', 'handover/assemble.py', 'handover/close.py', 'handover/retrieve.py'],
            oracle='封存前已签一件，另一件封存后才实签，按原交班号核对只引用先签的一件。',
        )

    def test_inconsistent_source_does_not_seal_partial_shift(self):
        left, right = self.start_pair()
        signed = self.api.expect('/request_capture', capture_args('for-source-check'))
        self.assertEqual({'left': left, 'right': right}, signed['original'])
        # Simulate a damaged archive by removing one stored history row after signature.
        with self.app.database.write() as db:
            db.execute('DELETE FROM appearances WHERE op_id = ?', (left['op_id'],))
        args = {'scene_id': SCENE, 'shift_id': 'unverifiable'}
        result = self.api.expect('/close_shift', args, status=409)
        self.assertEqual('capture_source_mismatch', result['error'])
        self.assertEqual('unknown_shift', self.api.expect('/read_shift', query={'shift_id': args['shift_id']}, status=404)['error'])
