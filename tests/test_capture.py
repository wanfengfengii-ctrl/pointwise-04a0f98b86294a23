from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from socket import SHUT_RDWR

from tests.support import Gate, LEFT, RIGHT, SCENE, RehearsalTest, capture_args, scenario


def _numbers(result):
    if result['status'] == 'signed':
        return tuple(result['original'][side]['number'] for side in ('left', 'right'))
    return None


class CaptureTests(RehearsalTest):
    def test_captures_joint_display(self):
        left, right = self.start_pair()
        stable = self.api.expect('/request_capture', capture_args('stable'))
        self.assertEqual({'left': left, 'right': right}, stable['original'])
        self.assertTrue(stable['receipt'])
        observations = []
        pairs = []

        def record_pair():
            pair = tuple(self.view(screen)['appearance']['number'] for screen in (LEFT, RIGHT))
            pairs.append(pair)

        record_pair()

        def after_read(event):
            if event['capture_id'] != 'aba':
                return
            observations.append((event['screen_id'], event['number']))
            if len(observations) == 1 and event['screen_id'] == LEFT:
                self.show('aba-left-b', LEFT, self.original_edition, 2)
                record_pair()
                self.show('aba-right-second', RIGHT, self.original_edition, 1)
                record_pair()
            if len(observations) == 2 and event['screen_id'] == RIGHT:
                self.show('aba-right-first', RIGHT, self.original_edition, 0)
                record_pair()
                self.show('aba-left-a', LEFT, self.original_edition, 0)
                record_pair()

        self.handlers['capture_observed'] = after_read
        status, result = self.api.call('/request_capture', capture_args('aba'))
        self.assertIn(status, (200, 202), result)
        if status == 200:
            self.assertIn(_numbers(result), pairs, 'CAPTURE_PAIR_NEVER_SHARED')
        self.assertEqual([(1, 1), (2, 1), (2, 2), (2, 3), (3, 3)], pairs)
        self.assertEqual([(LEFT, 1), (RIGHT, 2), (LEFT, 3)], observations)
        self.assertEqual(202, status)
        self.assertNotIn('receipt', result)
        self.assertNotIn('original', result)
        self.assertEqual(result, self.api.expect('/read_capture', query={'capture_id': 'aba'}, status=202))
        self.handlers.clear()
        recovered = self.api.expect('/request_capture', capture_args('aba'))
        self.assertEqual((3, 3), _numbers(recovered))
        for side, screen in [('left', LEFT), ('right', RIGHT)]:
            self.assertEqual(self.view(screen)['appearance'], recovered['original'][side])
        scenario(
            'v5.same_text_aba', inputs={'observations': observations, 'pairs_in_order': pairs},
            expected={'status': 'pending', 'has_receipt': False},
            actual={'status': result['status'], 'has_receipt': 'receipt' in result},
            downstream_expected=[3, 3], downstream_actual=list(_numbers(recovered)),
            code_paths=['screen/store.py', 'screen/evidence.py', 'capture/observations.py', 'capture/issue.py'],
            oracle='逐次真实换画后查询双屏。R2 只和 L2 同显，稳定续办时两屏均为第三任次。',
        )

    def test_disjoint_observations(self):
        self.start_pair()
        changed = False

        def after_read(event):
            nonlocal changed
            if not changed and event['screen_id'] == LEFT:
                changed = True
                self.show('disjoint-left', LEFT, self.original_edition, 2)
                self.show('disjoint-right', RIGHT, self.original_edition, 1)

        self.handlers['capture_observed'] = after_read
        status, result = self.api.call('/request_capture', capture_args('disjoint'))
        self.assertIn(status, (200, 202), result)
        if status == 200:
            self.assertIn(_numbers(result), [(1, 1), (2, 1), (2, 2)], 'CAPTURE_PAIR_NEVER_SHARED')
        self.assertTrue(changed)
        self.assertEqual((2, 2), tuple(self.view(screen)['appearance']['number'] for screen in (LEFT, RIGHT)))
        self.assertEqual(202, status)
        self.assertNotIn('receipt', result)

    def test_capture_outage_and_resume(self):
        left, right = self.start_pair()
        with self.app.registry.suspend_observations(SCENE, RIGHT):
            result = self.api.expect('/request_capture', capture_args('resume'), status=202)
            self.assertEqual('pending', result['status'])
            self.assertNotIn('original', result)
            self.assertNotIn('receipt', result)
            self.assertEqual('pending', self.view(RIGHT, status=202)['status'])
            self.assertEqual(result, self.api.expect('/read_capture', query={'capture_id': 'resume'}, status=202))
            newer = self.show('outage-left', LEFT, self.original_edition, 2)
            newest_right = self.show('outage-right', RIGHT, self.original_edition, 1)
            self.assertEqual(left['number'] + 1, newer['number'])
            self.assertEqual(right['number'] + 1, newest_right['number'])
        self.reopen()
        self.assertEqual(result, self.api.expect('/read_capture', query={'capture_id': 'resume'}, status=202))
        resumed = self.api.expect('/request_capture', capture_args('resume'))
        self.assertEqual({'left': newer, 'right': newest_right}, resumed['original'])
        self.assertTrue(resumed['receipt'])
        self.assertEqual('unknown_capture', self.api.expect('/read_capture', query={'capture_id': 'missing'}, status=404)['error'])
        self.assertEqual('capture_number_conflict', self.api.expect(
            '/request_capture', dict(capture_args('resume'), right_screen=LEFT), status=409,
        )['error'])

    def test_empty_screen_leaves_capture_pending(self):
        edition = self.edition()
        self.show('only-left', LEFT, edition, 0)
        pending = self.api.expect('/request_capture', capture_args('empty-right'), status=202)
        self.assertEqual('pending', pending['status'])
        self.assertNotIn('receipt', pending)
        reversed_args = dict(capture_args('reversed'), left_screen=RIGHT, right_screen=LEFT)
        self.assertEqual('invalid_capture_screens', self.api.expect('/request_capture', reversed_args, status=422)['error'])

    def test_capture_disconnect_does_not_block_screens(self):
        self.start_pair()
        gate = Gate()
        read_once = False

        def observed(event):
            nonlocal read_once
            if event['capture_id'] == 'disconnected' and not read_once:
                read_once = True
                gate.pause()

        self.handlers['capture_observed'] = observed
        with closing(self.api.start('/request_capture', capture_args('disconnected'))) as caller:
            try:
                gate.wait()
                caller.sock.shutdown(SHUT_RDWR)
                caller.close()
                left = self.show('left-while-disconnected', LEFT, self.original_edition, 2)
                right = self.show('right-while-disconnected', RIGHT, self.original_edition, 1)
                self.assertEqual(left, self.view(LEFT)['appearance'])
                self.assertEqual(right, self.view(RIGHT)['appearance'])
                self.assertEqual((2, 2), (left['number'], right['number']))
                self.api.expect('/read_capture', query={'capture_id': 'disconnected'}, status=202)
            finally:
                gate.release.set()
        self.reopen()
        still_pending = self.api.expect('/read_capture', query={'capture_id': 'disconnected'}, status=202)
        self.assertNotIn('receipt', still_pending)
        continued = self.api.expect('/request_capture', capture_args('disconnected'))
        self.assertEqual({'left': left, 'right': right}, continued['original'])

    def test_lost_receipt_reopens(self):
        left, right = self.start_pair()
        gate = Gate()
        moved = []

        def proven(event):
            if event['capture_id'] == 'lost':
                moved.append(self.show('left-before-issue', LEFT, self.original_edition, 2))
                moved.append(self.show('right-before-issue', RIGHT, self.original_edition, 1))

        def before_reply(event):
            if event['path'] == '/request_capture' and event['capture_id'] == 'lost' and event['status'] == 200:
                gate.pause()

        self.handlers.update(capture_proven=proven, before_reply=before_reply)
        with closing(self.api.start('/request_capture', capture_args('lost'))) as caller:
            try:
                gate.wait()
                self.assertEqual([2, 2], [frame['number'] for frame in moved])
                signed = self.api.expect('/read_capture', query={'capture_id': 'lost'})
                self.assertEqual({'left': left, 'right': right}, signed['original'])
                self.assertTrue(signed['receipt'])
                caller.sock.shutdown(SHUT_RDWR)
                caller.close()
            finally:
                gate.release.set()
        self.show('left-after-lost-reply', LEFT, self.original_edition, 0)
        self.show('right-after-lost-reply', RIGHT, self.original_edition, 0)
        self.handlers.clear()
        self.reopen()
        self.assertEqual(signed, self.api.expect('/request_capture', capture_args('lost')))
        self.assertEqual(signed, self.api.expect('/read_capture', query={'capture_id': 'lost'}))
        changed = self.api.expect('/request_capture', dict(capture_args('lost'), left_screen=RIGHT), status=409)
        self.assertEqual('capture_number_conflict', changed['error'])
        self.assertEqual((3, 3), tuple(self.view(screen)['appearance']['number'] for screen in (LEFT, RIGHT)))

    def test_parallel_requests_share_first_receipt(self):
        self.start_pair()
        request = capture_args('parallel-capture')
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.api.expect, '/request_capture', request) for _ in range(2)]
            first, second = [future.result() for future in futures]
        self.assertEqual(first, second)
        self.assertEqual(first, self.api.expect('/read_capture', query={'capture_id': request['capture_id']}))
