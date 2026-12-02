"""勘误跨端流程：真实本机 HTTP + 两端独立库的断言。

覆盖 PLACARD.md 的裁决分支：旧更新已实显按真实旧任次、勘误先办按初始任次、
暂缓返 202、勘误后旧更新失格 409、空改动核办、同号同参复领、重开、发行台
停机、异参/串件/未知/格式错误，以及另一屏普通换画照常。
"""
import http.client
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import placard_demo
from handover.http import make_handler
from screen.placard import decode_text
from tests.support import Api, JoiningServer, LEFT, RIGHT, SCENE, publish_proof, revise_and_proof, show_args


@contextmanager
def role_server(directory, role, peer_port=None):
    runtime = placard_demo.Runtime(Path(directory), role, peer_port=peer_port)
    server = JoiningServer(('127.0.0.1', 0), make_handler(runtime))
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05})
    thread.start()
    try:
        yield runtime, Api(server.server_address), server
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


class PairHarness:
    """两个独立工作目录、两套独立库，发行台经 peer-port 指向现场。"""

    def __init__(self, root, prepare_fixture=True):
        self.root = Path(root)
        self.issuer_dir = self.root / 'issuer'
        self.field_dir = self.root / 'field'
        self._cms = []
        self.field = self._start('field', self.field_dir)
        self.issuer = self._start('issuer', self.issuer_dir, peer_port=self.field.api.address[1])
        self.sample = None
        self.cid = None
        self.reg = None
        if prepare_fixture:
            self.sample = placard_demo.prepare(
                self.issuer.runtime, self.issuer.api, self.field.runtime, self.field.api)
            self.cid = 'corr-test-001'
            self.reg = {
                'correction_id': self.cid,
                'scene_id': SCENE,
                'screen_id': LEFT,
                'initial_number': self.sample['binding']['initial_number'],
                'old_op_id': self.sample['binding']['old_op_id'],
                'edition_id': self.sample['target_edition_id'],
            }

    def _start(self, role, directory, peer_port=None):
        cm = role_server(directory, role, peer_port=peer_port)
        runtime, api, server = cm.__enter__()
        self._cms.append(cm)
        return SimpleNamespace(runtime=runtime, api=api, server=server, cm=cm)

    def stop(self, handle):
        handle.cm.__exit__(None, None, None)
        if handle.cm in self._cms:
            self._cms.remove(handle.cm)

    def stop_issuer(self):
        self.stop(self.issuer)
        self.issuer = None

    def restart_field(self):
        self.stop(self.field)
        self.field = self._start('field', self.field_dir)

    def restart_issuer(self):
        if self.issuer is not None:
            self.stop(self.issuer)
        self.issuer = self._start('issuer', self.issuer_dir, peer_port=self.field.api.address[1])

    def close(self):
        for cm in reversed(self._cms):
            cm.__exit__(None, None, None)
        self._cms.clear()

    def apply_body(self, **overrides):
        body = {'correction_id': self.cid, 'scene_id': SCENE, 'screen_id': LEFT}
        body.update(overrides)
        return body


def commission_texts(issue_api, field_runtime, texts, op_prefix='old-custom'):
    """按指定三帧文本准备一套同构夹具（初始/旧更新/目标）。"""
    editions = []
    for text in texts:
        _, proof = revise_and_proof(
            issue_api, {'left': [{'position': 0, 'text': text}], 'right': []})
        editions.append(publish_proof(issue_api, proof))
    initial_edition, old_edition, target_edition = editions
    initial_values = decode_text(initial_edition['frames']['left'][0]['text'])
    old_values = decode_text(old_edition['frames']['left'][0]['text'])
    old_show = show_args(f'{op_prefix}-close', LEFT, old_edition, 0)
    binding = {
        'scene_id': SCENE, 'screen_id': LEFT, 'position': 0,
        'initial_number': 1, 'initial_op_id': f'{op_prefix}-initial',
        'initial_edition_id': initial_edition['edition_id'],
        'old_op_id': old_show['op_id'], 'old_edition_id': old_edition['edition_id'],
    }
    field_runtime.device.commission(dict(binding, old_values=old_values), initial_values)
    return binding, old_show, target_edition['edition_id']


class CorrectionCrossEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(prefix='corr-test-')
        self.addCleanup(self.tmp.cleanup)
        self.h = PairHarness(self.tmp.name)
        self.addCleanup(self.h.close)

    def test_old_displayed_first_correction_follows_real_old_number(self):
        h = self.h
        # 旧更新先在现场按原参首显，回报没有送到发行台。
        old_reply = h.field.api.expect('/show', h.sample['old_show'])
        self.assertEqual(2, old_reply['number'])
        self.assertEqual(
            [{'field': 'state', 'from': '开放', 'to': '关闭'}], old_reply['changes'])
        self.assertEqual({'door': '北门', 'state': '关闭'}, old_reply['values'])

        # 登记：发行台核对目标定稿存在，并把案卷送到现场；现场报妥。
        status, registered = h.issuer.api.call('/corrections', h.reg)
        self.assertEqual(202, status)
        self.assertEqual(
            {'correction_id': h.cid, 'ready': True, 'missing': ['screen_receipt']}, registered)
        pending = h.issuer.api.expect(
            '/corrections', query={'correction_id': h.cid}, status=202)
        self.assertEqual(registered, pending)
        self.assertIsNone(h.issuer.runtime.corrections.read(h.cid).receipt)

        # 现场办理：以真实旧任次 2 为基，只写 door。
        status, applied = h.field.api.call('/apply_correction', h.apply_body())
        self.assertEqual(200, status, applied)
        receipt = applied['receipt']
        self.assertEqual({
            'correction_id': h.cid, 'scene_id': SCENE, 'screen_id': LEFT,
            'base_number': 2, 'number': 3, 'edition_id': h.sample['target_edition_id'],
            'changes': [{'field': 'door', 'from': '北门', 'to': '东门'}],
        }, receipt)

        # 成功失答后同号同参复领同一份。
        self.assertEqual(applied, h.field.api.expect('/apply_correction', h.apply_body()))
        self.assertEqual(
            applied, h.field.api.expect('/screen_correction', query={'correction_id': h.cid}))

        placard = h.field.api.expect('/placard', query={'scene_id': SCENE, 'screen_id': LEFT})
        self.assertEqual({'door': '东门', 'state': '关闭'}, placard['current']['values'])
        self.assertEqual([1, 2, 3], [row['number'] for row in placard['history']])
        self.assertEqual(['initial-north', 'old-north-close', h.cid],
                         [row['op_id'] for row in placard['history']])
        current_receipt = {
            'correction_id': placard['current']['op_id'],
            'scene_id': placard['current']['scene_id'],
            'screen_id': placard['current']['screen_id'],
            'base_number': placard['current']['base_number'],
            'number': placard['current']['number'],
            'edition_id': placard['current']['edition_id'],
            'changes': placard['current']['changes'],
        }
        self.assertEqual(receipt, current_receipt)

        # 发行台尚未核回：查单仍 202 且不推进。
        self.assertEqual(
            {'correction_id': h.cid, 'ready': True, 'missing': ['screen_receipt']},
            h.issuer.api.expect('/corrections', query={'correction_id': h.cid}, status=202))

        # 同号同参 POST 核回，两端拿到同一份 receipt。
        reconciled = h.issuer.api.expect('/corrections', h.reg)
        self.assertEqual({'correction_id': h.cid, 'receipt': receipt}, reconciled)
        self.assertEqual(reconciled, h.issuer.api.expect(
            '/corrections', query={'correction_id': h.cid}))
        self.assertEqual(reconciled, h.issuer.api.expect('/corrections', h.reg))

        # 已成立的旧首执仍可原参复领；非原参换画被拒。
        self.assertEqual(old_reply, h.field.api.expect('/show', h.sample['old_show']))
        denied = h.field.api.expect(
            '/show', dict(h.sample['old_show'], op_id='another-op'), status=409)
        self.assertEqual('controlled_placard_locked', denied['error'])

        # 另一屏 east 的普通换画不受影响（现场独立库自行发行）。
        _, proof = revise_and_proof(
            h.field.api, {'left': [], 'right': [{'position': 0, 'text': '东屏照常'}]})
        east_edition = publish_proof(h.field.api, proof)
        east = h.field.api.expect(
            '/show', show_args('east-ordinary-corr-test', RIGHT, east_edition, 0))
        self.assertEqual(1, east['number'])
        self.assertEqual('东屏照常', east['frame']['text'])

        # 两库独立：现场库没有发行台的目标定稿。
        h.field.api.expect(
            '/edition', query={'edition_id': h.sample['target_edition_id']}, status=404)

    def test_correction_first_basis_initial_blocks_old_then_disqualifies(self):
        h = self.h
        registered = h.issuer.api.expect('/corrections', h.reg, status=202)
        self.assertEqual(
            {'correction_id': h.cid, 'ready': True, 'missing': ['screen_receipt']}, registered)

        # 报妥后、勘误首显前，旧更新首次实显临时受阻 → 202。
        status, blocked = h.field.api.call('/show', h.sample['old_show'])
        self.assertEqual(202, status)
        self.assertEqual(h.cid, blocked['correction_id'])
        self.assertEqual('temporarily_blocked', blocked['status'])

        # 先办勘误：依据任次 1，门名与状态两栏都写，顺序 door 后 state。
        applied = h.field.api.expect('/apply_correction', h.apply_body())
        receipt = applied['receipt']
        self.assertEqual(1, receipt['base_number'])
        self.assertEqual(2, receipt['number'])
        self.assertEqual([
            {'field': 'door', 'from': '北门', 'to': '东门'},
            {'field': 'state', 'from': '开放', 'to': '关闭'},
        ], receipt['changes'])

        placard = h.field.api.expect('/placard', query={'scene_id': SCENE, 'screen_id': LEFT})
        self.assertEqual({'door': '东门', 'state': '关闭'}, placard['current']['values'])
        self.assertEqual([1, 2], [row['number'] for row in placard['history']])
        self.assertEqual([h.cid], [row['op_id'] for row in placard['history'] if row['number'] == 2])

        # 勘误首显后，未实显的旧更新失去首次资格 → 409。
        rejected = h.field.api.expect('/show', h.sample['old_show'], status=409)
        self.assertEqual('old_update_disqualified', rejected['error'])
        # 再办勘误仍是同一份首执。
        self.assertEqual(applied, h.field.api.expect('/apply_correction', h.apply_body()))

        # 核回发行台。
        reconciled = h.issuer.api.expect('/corrections', h.reg)
        self.assertEqual(receipt, reconciled['receipt'])

    def test_both_columns_already_target_records_empty_changes(self):
        tmp2 = TemporaryDirectory(prefix='corr-empty-')
        self.addCleanup(tmp2.cleanup)
        h = PairHarness(tmp2.name, prepare_fixture=False)
        self.addCleanup(h.close)
        h.issuer.api.expect('/seed', {})
        h.field.api.expect('/seed', {})
        binding, old_show, target_id = commission_texts(
            h.issuer.api, h.field.runtime, ('北门｜开放', '北门｜关闭', '北门｜关闭'),
            op_prefix='empty-case')
        cid = 'corr-empty-001'
        reg = {
            'correction_id': cid, 'scene_id': SCENE, 'screen_id': LEFT,
            'initial_number': binding['initial_number'],
            'old_op_id': binding['old_op_id'], 'edition_id': target_id,
        }
        # 旧更新先写成与目标同面（北门｜关闭），其回报缺失。
        old_reply = h.field.api.expect('/show', old_show)
        self.assertEqual({'door': '北门', 'state': '关闭'}, old_reply['values'])
        h.issuer.api.expect('/corrections', reg, status=202)

        applied = h.field.api.expect(
            '/apply_correction',
            {'correction_id': cid, 'scene_id': SCENE, 'screen_id': LEFT})
        self.assertEqual([], applied['receipt']['changes'])
        self.assertEqual(2, applied['receipt']['base_number'])
        self.assertEqual(3, applied['receipt']['number'])
        placard = h.field.api.expect('/placard', query={'scene_id': SCENE, 'screen_id': LEFT})
        self.assertEqual({'door': '北门', 'state': '关闭'}, placard['current']['values'])
        self.assertEqual([], placard['current']['changes'])
        self.assertEqual(cid, placard['current']['op_id'])
        # 空清单首执同样可复领、可核回。
        self.assertEqual(applied, h.field.api.expect(
            '/apply_correction', {'correction_id': cid, 'scene_id': SCENE, 'screen_id': LEFT}))
        reconciled = h.issuer.api.expect('/corrections', reg)
        self.assertEqual(applied['receipt'], reconciled['receipt'])

    def test_error_matrix_conflict_unknown_format_cross_wire(self):
        h = self.h
        h.issuer.api.expect('/corrections', h.reg, status=202)

        # 同号异参 → 409。
        self.assertEqual('correction_number_conflict',
                         h.issuer.api.expect('/corrections', dict(h.reg, edition_id=1),
                                             status=409)['error'])
        self.assertEqual('correction_number_conflict',
                         h.issuer.api.expect('/corrections', dict(h.reg, scene_id='other-scene'),
                                             status=409)['error'])
        self.assertEqual('correction_number_conflict',
                         h.issuer.api.expect('/corrections', dict(h.reg, old_op_id='other-op'),
                                             status=409)['error'])

        # 未知引用 → 404。
        self.assertEqual('unknown_correction',
                         h.issuer.api.expect('/corrections', query={'correction_id': 'nope'},
                                              status=404)['error'])
        self.assertEqual('unknown_correction',
                         h.field.api.expect('/apply_correction', h.apply_body(correction_id='nope'),
                                            status=404)['error'])
        self.assertEqual('unknown_correction',
                         h.field.api.expect('/screen_correction', query={'correction_id': 'nope'},
                                            status=404)['error'])
        self.assertEqual('unknown_edition',
                         h.issuer.api.expect(
                             '/corrections', dict(h.reg, correction_id='corr-bad-edition',
                                                   edition_id=999999), status=404)['error'])

        # 串件：办理号绑定 west，却用 east 请求现场办理 → 409，且不产生首执。
        cross = h.field.api.expect(
            '/apply_correction', h.apply_body(screen_id=RIGHT), status=409)
        self.assertEqual('correction_number_conflict', cross['error'])
        self.assertIsNone(h.field.runtime.corrections.read(h.cid).receipt)

        # 格式错误 → 400。
        bad_bodies = [
            {},
            {k: v for k, v in h.reg.items() if k != 'old_op_id'},
            dict(h.reg, extra='x'),
            dict(h.reg, initial_number='1'),
            dict(h.reg, initial_number=0),
            dict(h.reg, initial_number=True),
            dict(h.reg, edition_id='3'),
            dict(h.reg, correction_id='  corr-test-001'),
            ['not', 'an', 'object'],
        ]
        for body in bad_bodies:
            status, result = h.issuer.api.call('/corrections', body)
            self.assertEqual(400, status, f'body={body!r} got {status}: {result}')
        status, result = h.field.api.call(
            '/apply_correction', {'correction_id': h.cid})
        self.assertEqual(400, status, result)
        # 缺查询参数 → 400。
        conn = http.client.HTTPConnection(*h.issuer.api.address, timeout=8)
        try:
            conn.request('GET', '/corrections')
            with conn.getresponse() as response:
                self.assertEqual(400, response.status)
                response.read()
        finally:
            conn.close()
        # 非法 JSON → 400。
        conn = http.client.HTTPConnection(*h.issuer.api.address, timeout=8)
        try:
            conn.request('POST', '/corrections', b'{not json',
                         {'Content-Type': 'application/json'})
            with conn.getresponse() as response:
                self.assertEqual(400, response.status)
                payload = json.load(response)
                self.assertEqual('invalid_json', payload['error'])
        finally:
            conn.close()

        # 登记参数字段与现场已装记录不符（初始任次/旧更新号）→ 现场拒受 409，
        # 发行台保留欠备妥登记，查单列 screen_ready。
        for field_name, bad_value in (('initial_number', 999), ('old_op_id', 'wrong-old-op')):
            cid = f'corr-cross-wire-{field_name}'
            bad_reg = dict(h.reg, correction_id=cid, **{field_name: bad_value})
            status, result = h.issuer.api.call('/corrections', bad_reg)
            self.assertEqual(409, status, (field_name, result))
            self.assertEqual('correction_cross_wired', result['error'])
            snapshot = h.issuer.api.expect('/corrections', query={'correction_id': cid}, status=202)
            self.assertEqual(
                {'correction_id': cid, 'ready': False, 'missing': ['screen_ready']}, snapshot)

    def test_issuer_outage_field_continues_then_restart_reconciles(self):
        h = self.h
        h.issuer.api.expect('/corrections', h.reg, status=202)
        issuer_port = h.issuer.api.address[1]
        h.stop_issuer()

        # 发行台停机：端口已不可达。
        conn = http.client.HTTPConnection('127.0.0.1', issuer_port, timeout=2)
        try:
            conn.request('GET', '/health')
            self.fail('发行台停机后仍可连接')
        except OSError:
            pass
        finally:
            conn.close()

        # 现场凭已送达案卷独立首执（旧更新未实显，以初始任次 1 为基）。
        applied = h.field.api.expect('/apply_correction', h.apply_body())
        self.assertEqual(1, applied['receipt']['base_number'])
        self.assertEqual(2, applied['receipt']['number'])
        self.assertEqual(2, len(applied['receipt']['changes']))

        # 重开发行台（同库）：查单不推进，仍欠首执。
        h.restart_issuer()
        pending = h.issuer.api.expect(
            '/corrections', query={'correction_id': h.cid}, status=202)
        self.assertEqual(['screen_receipt'], pending['missing'])
        reconciled = h.issuer.api.expect('/corrections', h.reg)
        self.assertEqual(applied['receipt'], reconciled['receipt'])

        # 重开现场库：记录与首执原样可领。
        h.restart_field()
        self.assertEqual(
            applied, h.field.api.expect('/screen_correction', query={'correction_id': h.cid}))
        placard = h.field.api.expect('/placard', query={'scene_id': SCENE, 'screen_id': LEFT})
        self.assertEqual(2, placard['current']['number'])
        self.assertEqual('东门', placard['current']['values']['door'])
        self.assertEqual('关闭', placard['current']['values']['state'])
        self.assertEqual(applied, h.field.api.expect('/apply_correction', h.apply_body()))

    def test_parallel_apply_shares_one_first_receipt(self):
        h = self.h
        h.issuer.api.expect('/corrections', h.reg, status=202)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(h.field.api.expect, '/apply_correction', h.apply_body())
                        for _ in range(2)]
            first, second = [future.result() for future in futures]
        self.assertEqual(first, second)
        placard = h.field.api.expect('/placard', query={'scene_id': SCENE, 'screen_id': LEFT})
        correction_rows = [row for row in placard['history'] if row['op_id'] == h.cid]
        self.assertEqual(1, len(correction_rows))
        self.assertEqual(2, correction_rows[0]['number'])
        self.assertEqual(first['receipt'], second['receipt'])

    def test_query_and_apply_are_read_only_before_registration(self):
        h = self.h
        self.assertEqual('unknown_correction',
                         h.field.api.expect('/screen_correction',
                                             query={'correction_id': 'never'}, status=404)['error'])
        self.assertEqual('unknown_correction',
                         h.issuer.api.expect('/corrections',
                                              query={'correction_id': 'never'}, status=404)['error'])


if __name__ == '__main__':
    unittest.main()
