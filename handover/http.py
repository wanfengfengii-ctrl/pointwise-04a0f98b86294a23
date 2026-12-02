import argparse
import json
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from capture.intake import read_capture, request_capture
from capture.store import CaptureStore
from editorial.assets import AssetStore
from editorial.import_batch import import_assets, seed_sample_assets
from editorial.layout import position_number
from editorial.revisions import RevisionStore, revise
from handover.close import close_shift
from handover.retrieve import read_referenced_capture, read_shift
from handover.store import ShiftStore
from rehearsal_core import Database, Problem, identifier, json_text, positive_number, require_fields
from release.catalog import load_edition
from release.issue import proof_revision, publish
from release.store import ReleaseStore
from screen.evidence import view
from screen.play import show
from screen.session import Scene, ScreenRegistry
from screen.store import ScreenStore


SAMPLE_DIR = Path(__file__).resolve().parents[1] / 'samples'
MAX_BODY_BYTES = 1024 * 1024
MAX_SQLITE_ID = (1 << 63) - 1


def _id(value, field):
    number = positive_number(value, field)
    if number > MAX_SQLITE_ID:
        raise Problem(404, f'unknown_{field.removesuffix("_id")}', '编号不存在')
    return number


def _query_id(value, field):
    try:
        if not value.isascii() or not value.isdecimal():
            raise ValueError(value)
        number = int(value)
    except ValueError as error:
        raise Problem(400, 'invalid_number', f'{field} 需要正整数') from error
    return _id(number, field)


def _capture_response(record):
    return (200 if record.status == 'signed' else 202), record.as_response()


@dataclass
class Rehearsal:
    database: Database
    assets: AssetStore
    revisions: RevisionStore
    releases: ReleaseStore
    registry: ScreenRegistry
    screens: ScreenStore
    captures: CaptureStore
    shifts: ShiftStore
    events: Callable[[str, dict], None] | None = None

    def notify(self, event, details):
        if self.events is not None:
            self.events(event, details)

    def seed(self):
        with (SAMPLE_DIR / 'rehearsal.json').open(encoding='utf-8') as source:
            scene = Scene(**json.load(source)['scene'])
        with self.database.write() as db:
            assets = seed_sample_assets(self.assets, SAMPLE_DIR / 'assets.json', db)
            self.registry.seed_scene(scene, db)
        return {'scene': asdict(scene), 'assets': assets}

    def _registered(self, order):
        self.notify('show_registered', {
            'op_id': order.op_id, 'scene_id': order.scene_id, 'screen_id': order.screen_id,
        })

    def get(self, path, query):
        match path:
            case '/assets':
                require_fields(query, ('asset_id',))
                card = self.assets.read(identifier(query['asset_id'], 'asset_id'))
                if card is None:
                    raise Problem(404, 'unknown_asset', '图卡不存在')
                return 200, asdict(card)
            case '/edition':
                require_fields(query, ('edition_id',))
                return 200, asdict(load_edition(self.releases, _query_id(query['edition_id'], 'edition_id')))
            case '/view':
                require_fields(query, ('scene_id', 'screen_id'))
                observation = view(
                    self.registry, self.screens, identifier(query['scene_id'], 'scene_id'),
                    identifier(query['screen_id'], 'screen_id'),
                )
                return (202 if observation.status == 'pending' else 200), asdict(observation)
            case '/read_capture':
                require_fields(query, ('capture_id',))
                return _capture_response(read_capture(self.captures, identifier(query['capture_id'], 'capture_id')))
            case '/read_shift':
                require_fields(query, ('shift_id',))
                return 200, asdict(read_shift(self.shifts, identifier(query['shift_id'], 'shift_id')))
            case '/referenced_capture':
                require_fields(query, ('shift_id', 'capture_id'))
                record = read_referenced_capture(
                    self.shifts, self.captures, identifier(query['shift_id'], 'shift_id'),
                    identifier(query['capture_id'], 'capture_id'),
                )
                return 200, record.as_response()
            case _:
                raise Problem(404, 'unknown_route', '请求入口不存在')

    def post(self, path, body):
        match path:
            case '/seed':
                require_fields(body, ())
                return 200, self.seed()
            case '/assets':
                require_fields(body, ('cards',))
                return 200, import_assets(self.assets, body['cards'])
            case '/revise':
                return 200, asdict(revise(self.assets, self.revisions, body))
            case '/proof':
                require_fields(body, ('revision_id',))
                revision_id = _id(body['revision_id'], 'revision_id')
                return 200, asdict(proof_revision(self.revisions, self.releases, revision_id))
            case '/publish':
                require_fields(body, ('revision_id', 'confirmation'))
                return 200, asdict(publish(
                    self.revisions, self.releases, _id(body['revision_id'], 'revision_id'), body['confirmation'],
                ))
            case '/show':
                require_fields(body, ('op_id', 'scene_id', 'screen_id', 'edition_id', 'position'))
                appearance = show(
                    self.registry, self.releases, self.screens,
                    identifier(body['op_id'], 'op_id'), identifier(body['scene_id'], 'scene_id'),
                    identifier(body['screen_id'], 'screen_id'), _id(body['edition_id'], 'edition_id'),
                    position_number(body['position']), on_registered=self._registered,
                )
                return 200, asdict(appearance)
            case '/request_capture':
                fields = ('capture_id', 'scene_id', 'left_screen', 'right_screen')
                require_fields(body, fields)
                args = [identifier(body[field], field) for field in fields]
                record = request_capture(self.registry, self.screens, self.captures, *args, notify=self.notify)
                return _capture_response(record)
            case '/close_shift':
                require_fields(body, ('scene_id', 'shift_id'))
                record = close_shift(
                    self.registry, self.releases, self.screens, self.captures, self.shifts,
                    identifier(body['scene_id'], 'scene_id'), identifier(body['shift_id'], 'shift_id'),
                )
                return 200, asdict(record)
            case _:
                raise Problem(404, 'unknown_route', '请求入口不存在')


def build_rehearsal(workdir, *, events=None):
    directory = Path(workdir)
    directory.mkdir(parents=True, exist_ok=True)
    database = Database(directory / 'rehearsal.sqlite3')
    return Rehearsal(
        database, AssetStore(database), RevisionStore(database), ReleaseStore(database),
        ScreenRegistry(database), ScreenStore(database), CaptureStore(database), ShiftStore(database), events,
    )


def make_handler(rehearsal):
    class Handler(BaseHTTPRequestHandler):
        def log_request(self, code='-', size='-'):
            pass

        def _body(self):
            try:
                length = int(self.headers.get('Content-Length', '0'))
            except ValueError as error:
                raise Problem(400, 'invalid_length', '请求体长度错误') from error
            if length < 1 or length > MAX_BODY_BYTES:
                raise Problem(400, 'invalid_length', '请求体须为 1 至 1048576 字节')
            try:
                return json.loads(self.rfile.read(length).decode('utf-8'))
            except (ValueError, RecursionError) as error:
                raise Problem(400, 'invalid_json', '请求体须为有效 JSON') from error

        def _respond(self, status, data):
            body = json_text(data).encode('ascii')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _run(self):
            try:
                try:
                    url = urlsplit(self.path)
                    values = parse_qs(url.query, keep_blank_values=True, strict_parsing=True, max_num_fields=16, errors='strict')
                except ValueError as error:
                    raise Problem(400, 'invalid_query', '查询参数格式错误') from error
                if any(len(items) != 1 for items in values.values()):
                    raise Problem(400, 'invalid_query', '查询参数不得重复')
                query = {key: items[0] for key, items in values.items()}
                if self.command == 'GET':
                    status, data = rehearsal.get(url.path, query)
                else:
                    require_fields(query, ())
                    status, data = rehearsal.post(url.path, self._body())
                rehearsal.notify('before_reply', {
                    'method': self.command, 'path': url.path, 'status': status, 'capture_id': data.get('capture_id'),
                })
            except Problem as error:
                status, data = error.status, {'error': error.code, 'message': error.message}
            try:
                self._respond(status, data)
            except ConnectionError:
                self.close_connection = True

        def do_GET(self):
            self._run()

        def do_POST(self):
            self._run()

    return Handler


def serve(workdir, port=8765, seed=False):
    rehearsal = build_rehearsal(workdir)
    if seed:
        rehearsal.seed()
    with ThreadingHTTPServer(('127.0.0.1', port), make_handler(rehearsal)) as server:
        print(json_text({'host': server.server_address[0], 'port': server.server_address[1]}), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


def main():
    parser = argparse.ArgumentParser(description='溪桥科学馆双屏讲解排练服务')
    parser.add_argument('--workdir', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--seed', action='store_true')
    args = parser.parse_args()
    try:
        serve(args.workdir, args.port, args.seed)
    except Problem as error:
        parser.exit(1, json_text({'error': error.code, 'message': error.message}) + '\n')


if __name__ == '__main__':
    main()
