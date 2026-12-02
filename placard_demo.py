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
from screen.placard import PlacardDevice, decode_text
from tests.support import Api, JoiningServer, LEFT, SCENE, publish_proof, revise_and_proof, show_args


class Runtime:
    def __init__(self, workdir, role, peer_port=None, events=None):
        self.workdir = Path(workdir)
        self.role = role
        self.peer_url = None if peer_port is None else f'http://127.0.0.1:{peer_port}'
        self.rehearsal = build_rehearsal(self.workdir, events=events)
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
        return self.rehearsal.get(path, query)

    def post(self, path, body):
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
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
