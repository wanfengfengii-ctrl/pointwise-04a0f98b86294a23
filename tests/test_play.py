from contextlib import closing
from concurrent.futures import ThreadPoolExecutor

from tests.support import Gate, LEFT, RIGHT, RehearsalTest, show_args


class PlayTests(RehearsalTest):
    def test_independent_screens(self):
        self.assertEqual({'scene_id': 'creek-tour', 'screen_id': LEFT, 'status': 'empty', 'appearance': None},
                         self.view(LEFT))
        left, right = self.start_pair()
        newer = self.show('change-left', LEFT, self.original_edition, 2)
        self.assertEqual(left['number'] + 1, newer['number'])
        self.assertEqual('乙', newer['frame']['text'])
        self.assertEqual(newer, self.view(LEFT)['appearance'])
        self.assertEqual(right, self.view(RIGHT)['appearance'])

    def test_queued_visibility(self):
        left, right = self.start_pair()
        gate = Gate()

        def registered(event):
            if event['op_id'] == 'queued-left':
                gate.pause()

        self.handlers['show_registered'] = registered
        body = show_args('queued-left', LEFT, self.original_edition, 2)
        with closing(self.api.start('/show', body)) as connection:
            try:
                gate.wait()
                self.assertEqual(left, self.view(LEFT)['appearance'])
                self.assertEqual(right, self.view(RIGHT)['appearance'])
            finally:
                gate.release.set()
            with connection.getresponse() as response:
                self.assertEqual(200, response.status)
                response.read()
        newer = self.view(LEFT)['appearance']
        self.assertEqual(2, newer['number'])
        self.assertEqual('乙', newer['frame']['text'])
        self.assertEqual(right, self.view(RIGHT)['appearance'])

    def test_redisplay_gets_new_appearance(self):
        left, _ = self.start_pair()
        middle = self.show('middle-left', LEFT, self.original_edition, 2)
        latest = self.show('again-left', LEFT, self.original_edition, 0)
        self.assertEqual(left['frame'], latest['frame'])
        self.assertEqual([1, 2, 3], [left['number'], middle['number'], latest['number']])
        self.assertEqual(latest, self.view(LEFT)['appearance'])

    def test_request_number_rejects_changes(self):
        left, right = self.start_pair()
        original = show_args('initial-left', LEFT, self.original_edition, 0)
        self.assertEqual(left, self.api.expect('/show', original))
        newer = self.show('new-left', LEFT, self.original_edition, 2)
        self.reopen()
        self.assertEqual(left, self.api.expect('/show', original))
        altered_requests = [dict(original, position=2), dict(original, screen_id=RIGHT), dict(original, scene_id='elsewhere')]
        for request in altered_requests:
            self.assertEqual('show_number_conflict', self.api.expect('/show', request, status=409)['error'])
        self.assertEqual(newer, self.view(LEFT)['appearance'])
        self.assertEqual(right, self.view(RIGHT)['appearance'])
        self.assertEqual(3, self.show('next-left', LEFT, self.original_edition, 2)['number'])

    def test_parallel_replays_commit_one_appearance(self):
        edition = self.edition()
        body = show_args('parallel-show', LEFT, edition, 0)
        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(self.api.expect, '/show', body) for _ in range(2)]
            first, second = [request.result() for request in requests]
        self.assertEqual(first, second)
        self.assertEqual(1, first['number'])
        self.assertEqual(2, self.show('after-parallel', LEFT, edition, 0)['number'])
