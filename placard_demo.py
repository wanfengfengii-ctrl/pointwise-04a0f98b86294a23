"""Launch the rehearsal HTTP service and exercise the placard fixture."""
import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

import check_project
from handover.http import build_rehearsal, make_handler
from rehearsal_core import Problem, identifier, require_fields
from screen import correction as correction_service
from screen.placard import PlacardDevice, decode_text
from tests.support import Api, JoiningServer, LEFT, RIGHT, SCENE, publish_proof, revise_and_proof, scenario, show_args


class Runtime:
    def __init__(self, workdir, role, peer_port=None, events=None):
        self.workdir = Path(workdir)
        self.role = role
        self.peer_url = None if peer_port is None else f'http://127.0.0.1:{peer_port}'
        self.rehearsal = build_rehearsal(self.workdir, events=events)
        self.corrections = correction_service.CorrectionStore(self.rehearsal.database)
        self.device = PlacardDevice(self.rehearsal.database) if role == 'field' else None

    @property
    def binding(self):
        try:
            return json.loads((self.workdir / 'placard-binding.json').read_text(encoding='utf-8'))
        except FileNotFoundError:
            return None

    def notify(self, event, details):
        self.rehearsal.notify(event, details)

    def get(self, path, query):
        if path == '/health':
            require_fields(query, ())
            return 200, {'status': 'ready'}
        if path == '/placard' and self.device is not None:
            require_fields(query, ('scene_id', 'screen_id'))
            scene_id = identifier(query['scene_id'], 'scene_id')
            screen_id = identifier(query['screen_id'], 'screen_id')
            return 200, self.device.inspect(scene_id, screen_id)
        if path == '/screen_correction' and self.device is not None:
            return correction_service.field_status(self.corrections, query)
        if path == '/corrections' and self.role in ('issuer', 'ordinary'):
            return correction_service.issuer_get(self.corrections, query)
        return self.rehearsal.get(path, query)

    def post(self, path, body):
        if path == '/apply_correction' and self.device is not None:
            return correction_service.field_apply(self.corrections, self.device, body)
        if path == '/internal/correction_dossier' and self.device is not None:
            return correction_service.field_sync(self.corrections, self.device, body)
        if path == '/corrections' and self.role in ('issuer', 'ordinary'):
            return correction_service.issuer_post(
                self.corrections, self.rehearsal, self.peer_url, body)
        if path == '/show' and self.device is not None:
            return correction_service.controlled_show(
                self.corrections, self.device, body,
                ordinary_post=lambda request_body: self.rehearsal.post(path, request_body),
            )
        return self.rehearsal.post(path, body)


@contextmanager
def running(workdir, role, *, peer_port=None, events=None):
    runtime = Runtime(workdir, role, peer_port, events)
    with JoiningServer(('127.0.0.1', 0), make_handler(runtime)) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05})
        thread.start()
        try:
            yield runtime, Api(server.server_address)
        finally:
            server.shutdown()
            thread.join()


def prepare(issuer, issue_api, field, field_api):
    """Place a known initial display and one installed old order into a fresh fixture."""
    issue_api.expect('/seed', {})
    field_api.expect('/seed', {})
    editions = []
    for text in ('北门｜开放', '北门｜关闭', '东门｜关闭'):
        _, proof = revise_and_proof(issue_api, {'left': [{'position': 0, 'text': text}], 'right': []})
        editions.append(publish_proof(issue_api, proof))
    initial, old, target = editions
    initial_values = decode_text(initial['frames']['left'][0]['text'])
    old_values = decode_text(old['frames']['left'][0]['text'])
    old_show = show_args('old-north-close', LEFT, old, 0)
    binding = {
        'scene_id': SCENE, 'screen_id': LEFT, 'position': 0,
        'initial_number': 1, 'initial_op_id': 'initial-north', 'initial_edition_id': initial['edition_id'],
        'old_op_id': old_show['op_id'], 'old_edition_id': old['edition_id'],
    }
    field.device.commission(dict(binding, old_values=old_values), initial_values)
    (issuer.workdir / 'placard-binding.json').write_text(json.dumps(binding), encoding='utf-8')
    return {'binding': binding, 'old_show': old_show, 'target_edition_id': target['edition_id']}


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def fixture_demo():
    with TemporaryDirectory(prefix='creek-placard-') as directory:
        issuer_dir, field_dir = Path(directory) / 'issuer', Path(directory) / 'field'
        with running(field_dir, 'field') as (field, field_api):
            with running(issuer_dir, 'issuer', peer_port=field_api.address[1]) as (issuer, issue_api):
                sample = prepare(issuer, issue_api, field, field_api)
                target = issue_api.expect('/edition', query={'edition_id': sample['target_edition_id']})
                require(target['frames']['left'][0]['text'] == '东门｜关闭', '定稿与样例不符')
                field_api.expect('/edition', query={'edition_id': sample['target_edition_id']}, status=404)
            query = {'scene_id': SCENE, 'screen_id': LEFT}
            before = field_api.expect('/placard', query=query)
            require(before['current']['values'] == {'door': '北门', 'state': '开放'}, '初始牌面不符')
            old_id = sample['binding']['old_edition_id']
            try:
                field.device.apply(SCENE, LEFT, 'test-port', old_id, 1, [
                    {'field': 'door', 'from': '北门', 'to': '临时门'},
                    {'field': 'state', 'from': '错误旧值', 'to': '关闭'},
                ])
            except Problem as error:
                require(error.code == 'device_mismatch', '端口没有按旧值拒绝')
            else:
                raise AssertionError('旧值不符的两栏写入成功')
            require(field_api.expect('/placard', query=query) == before, '拒绝后现场留下部分改动')
            state_write = {'field': 'state', 'from': '开放', 'to': '关闭'}
            old = field.device.apply(SCENE, LEFT, sample['old_show']['op_id'], old_id, 1, [state_write])
            after = field_api.expect('/placard', query=query)
            require(after['history'] == [before['current'], old], '现场记录错序')
        with running(field_dir, 'field') as (_, reopened):
            require(after == reopened.expect('/placard', query=query), '重开后现场实写记录改变')
        require(old['number'] == 2 and old['values'] == {'door': '北门', 'state': '关闭'}
                and old['changes'] == [state_write], '旧更新实际写入不符')
        print(json.dumps({'sample': sample, 'issued_target': target['edition_id'], 'field': after},
                         ensure_ascii=False))


CORRECTION_DEMO_ID = 'corr-east-gate-001'


def correction_demo():
    """经真实本机 HTTP 展示：旧更新失答时现场按真实旧面勘误，首执核回。

    全程两端各开一库：先让旧更新在现场按原参首显（回报遗失），发行台登记后
    把案卷送到现场；随后停掉发行台，现场独立按任次 2 办理只改门名的勘误；
    重开发行台后同号同参核回同一份首执，并重开现场复领。
    """
    import http.client

    with TemporaryDirectory(prefix='creek-correction-') as directory:
        issuer_dir, field_dir = Path(directory) / 'issuer', Path(directory) / 'field'
        summary = {}
        with running(field_dir, 'field') as (field, field_api):
            field_port = field_api.address[1]
            with running(issuer_dir, 'issuer', peer_port=field_port) as (issuer, issue_api):
                sample = prepare(issuer, issue_api, field, field_api)
                reg_body = {
                    'correction_id': CORRECTION_DEMO_ID,
                    'scene_id': SCENE,
                    'screen_id': LEFT,
                    'initial_number': sample['binding']['initial_number'],
                    'old_op_id': sample['binding']['old_op_id'],
                    'edition_id': sample['target_edition_id'],
                }

                old_reply = field_api.expect('/show', sample['old_show'])
                require(old_reply['number'] == 2, '旧更新首执任次应为 2')
                require(old_reply['changes'] == [{'field': 'state', 'from': '开放', 'to': '关闭'}],
                        '旧更新应只写状态栏')

                rogue = dict(sample['old_show'], op_id='rogue-show')
                denied = field_api.expect('/show', rogue, status=409)
                require(denied['error'] == 'controlled_placard_locked', '受控牌必须拒绝非原参换画')

                status, registered = issue_api.call('/corrections', reg_body)
                require(status == 202, f'勘误登记应返 202，实际 {status}: {registered}')
                require(registered == {
                    'correction_id': CORRECTION_DEMO_ID, 'ready': True,
                    'missing': ['screen_receipt'],
                }, f'登记报妥信封不符: {registered}')
                queried = issue_api.expect(
                    '/corrections', query={'correction_id': CORRECTION_DEMO_ID}, status=202)
                require(queried == registered, '登记后查单信封不符')
                require(issuer.corrections.read(CORRECTION_DEMO_ID).receipt is None,
                        '查单不得推进核回')
                issuer_port = issue_api.address[1]

            # 发行台已停机：现场仍可凭已送达的案卷独立办结。
            probe = http.client.HTTPConnection('127.0.0.1', issuer_port, timeout=2)
            try:
                probe.request('GET', '/health')
                probe.getresponse().read()
                raise AssertionError('演示中发行台应当已停机')
            except OSError:
                pass
            finally:
                probe.close()

            apply_body = {'correction_id': CORRECTION_DEMO_ID, 'scene_id': SCENE, 'screen_id': LEFT}
            status, applied = field_api.call('/apply_correction', apply_body)
            require(status == 200, f'现场勘误应返 200，实际 {status}: {applied}')
            receipt = applied['receipt']
            expected_receipt = {
                'correction_id': CORRECTION_DEMO_ID,
                'scene_id': SCENE,
                'screen_id': LEFT,
                'base_number': 2,
                'number': 3,
                'edition_id': sample['target_edition_id'],
                'changes': [{'field': 'door', 'from': '北门', 'to': '东门'}],
            }
            require(receipt == expected_receipt, f'勘误首执与真实旧面裁决不符: {receipt}')

            replayed = field_api.expect('/apply_correction', apply_body)
            require(replayed == applied, '成功失答后同号同参应复领同一份首执')
            field_order = field_api.expect(
                '/screen_correction', query={'correction_id': CORRECTION_DEMO_ID})
            require(field_order == applied, '现场查单应回同一份首执')

            placard = field_api.expect('/placard', query={'scene_id': SCENE, 'screen_id': LEFT})
            require(placard['current']['values'] == {'door': '东门', 'state': '关闭'},
                    '勘误后牌面应为东门｜关闭')
            require([item['number'] for item in placard['history']] == [1, 2, 3],
                    '实显任次序列应为 1、2、3')
            require([item['op_id'] for item in placard['history']] ==
                    ['initial-north', 'old-north-close', CORRECTION_DEMO_ID],
                    '实写操作号顺序不符')

            old_again = field_api.expect('/show', sample['old_show'])
            require(old_again == old_reply, '已成立的旧更新首执应原样复领')
            summary['field'] = {'receipt': receipt, 'placard': placard}

            _, proof = revise_and_proof(
                field_api, {'left': [], 'right': [{'position': 0, 'text': '东屏普通'}]})
            east_edition = publish_proof(field_api, proof)
            east_show = field_api.expect(
                '/show', show_args('east-ordinary-demo', RIGHT, east_edition, 0))
            require(east_show['number'] == 1 and east_show['frame']['text'] == '东屏普通',
                    '另一屏的普通换画必须照常')
            summary['east_ordinary'] = east_show

            with running(issuer_dir, 'issuer', peer_port=field_port) as (issuer2, issue_api2):
                pending = issue_api2.expect(
                    '/corrections', query={'correction_id': CORRECTION_DEMO_ID}, status=202)
                require(pending == {
                    'correction_id': CORRECTION_DEMO_ID, 'ready': True,
                    'missing': ['screen_receipt'],
                }, f'重开发行台核回前应仍欠首执: {pending}')
                reconciled = issue_api2.expect('/corrections', reg_body)
                require(reconciled == {'correction_id': CORRECTION_DEMO_ID, 'receipt': receipt},
                        '发行台核回的首执应与现场同一份')
                settled = issue_api2.expect(
                    '/corrections', query={'correction_id': CORRECTION_DEMO_ID})
                require(settled == reconciled, '核回后查单应返 200 同一份首执')
                redelivered = issue_api2.expect('/corrections', reg_body)
                require(redelivered == reconciled, '发行台同号同参复领应一致')

                conflict = issue_api2.expect(
                    '/corrections', dict(reg_body, edition_id=1), status=409)
                require(conflict['error'] == 'correction_number_conflict', '同号异参应返 409')
                missing = issue_api2.expect(
                    '/corrections', query={'correction_id': 'no-such-correction'}, status=404)
                require(missing['error'] == 'unknown_correction', '未知办理号应返 404')
                malformed = issue_api2.call('/corrections', {'correction_id': CORRECTION_DEMO_ID})
                require(malformed[0] == 400, '格式错误应返 400')
                summary['issuer'] = {'pending_before_reconcile': pending, 'reconciled': reconciled}

        with running(field_dir, 'field') as (_, field_api2):
            reopened_placard = field_api2.expect(
                '/placard', query={'scene_id': SCENE, 'screen_id': LEFT})
            require(reopened_placard == placard, '现场重开后实写记录发生变化')
            reopened_receipt = field_api2.expect(
                '/screen_correction', query={'correction_id': CORRECTION_DEMO_ID})
            require(reopened_receipt == applied, '现场重开后应能复领同一份首执')
            summary['field_reopen'] = {'placard': reopened_placard, 'receipt': reopened_receipt}

        scenario(
            'c9.correction_lost_old_receipt_real_face',
            inputs={'registration': reg_body, 'old_displayed_before_correction': True},
            expected={'base_number': 2, 'number': 3,
                      'changes': [{'field': 'door', 'from': '北门', 'to': '东门'}],
                      'issuer_reconciled': True},
            actual={'receipt': receipt,
                    'issuer_reconciled': summary['issuer']['reconciled'] ==
                    {'correction_id': CORRECTION_DEMO_ID, 'receipt': receipt}},
            downstream_expected={'history_numbers': [1, 2, 3], 'east_ordinary_number': 1},
            downstream_actual={
                'history_numbers': [item['number'] for item in placard['history']],
                'east_ordinary_number': east_show['number'],
            },
            code_paths=['screen/correction.py', 'screen/placard.py', 'placard_demo.py'],
            oracle='旧更新先实显（北门｜开放→北门｜关闭，任次2）而回报缺失；勘误以真实旧任次2为基，'
                   '仅写 door 北门→东门、勘误任次3；发行台停机期间现场首执，重开后同号同参核回同一份。',
        )
        print('CORRECTION_DEMO ' + json.dumps(summary, ensure_ascii=False, sort_keys=True))


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='command', required=True)
    serve = commands.add_parser('serve')
    serve.add_argument('--host', default='127.0.0.1', choices=['127.0.0.1'])
    serve.add_argument('--port', type=int, required=True)
    serve.add_argument('--workdir', type=Path, required=True)
    serve.add_argument('--role', choices=['ordinary', 'issuer', 'field'], default='ordinary')
    serve.add_argument('--peer-port', type=int)
    serve.add_argument('--seed', action='store_true')
    setup = commands.add_parser('prepare')
    setup.add_argument('issuer', type=Path)
    setup.add_argument('field', type=Path)
    commands.add_parser('fixture')
    commands.add_parser('verify')
    args = parser.parse_args()
    if args.command == 'serve':
        runtime = Runtime(args.workdir, args.role, args.peer_port)
        if args.seed:
            runtime.rehearsal.seed()
        with JoiningServer((args.host, args.port), make_handler(runtime)) as server:
            print(json.dumps({'host': args.host, 'port': server.server_port}), flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                return 0
    elif args.command == 'prepare':
        if args.issuer.resolve() == args.field.resolve() or args.issuer.exists() or args.field.exists():
            parser.error('prepare 需要两个不同的全新目录')
        with running(args.field, 'field') as (field, field_api):
            with running(args.issuer, 'issuer', peer_port=field_api.address[1]) as (issuer, issue_api):
                print(json.dumps(prepare(issuer, issue_api, field, field_api), ensure_ascii=False))
    else:
        if args.command == 'verify' and check_project.main():
            return 1
        fixture_demo()
        correction_demo()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
