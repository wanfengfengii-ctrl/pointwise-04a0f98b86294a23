import http.client
import json
import threading
import unittest
from contextlib import ExitStack, closing, contextmanager
from http.server import ThreadingHTTPServer
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from handover.http import SAMPLE_DIR, build_rehearsal, make_handler


SCENE = 'creek-tour'
LEFT = 'west'
RIGHT = 'east'
TIMEOUT = 8


def sample_cues():
    with (SAMPLE_DIR / 'rehearsal.json').open(encoding='utf-8') as source:
        return json.load(source)['cues']


class Api:
    def __init__(self, address):
        self.address = address

    def start(self, path, body):
        connection = http.client.HTTPConnection(*self.address, timeout=TIMEOUT)
        try:
            connection.request('POST', path, json.dumps(body), {'Content-Type': 'application/json'})
        except BaseException:
            connection.close()
            raise
        return connection

    def call(self, path, body=None, *, query=None):
        if body is None:
            connection = http.client.HTTPConnection(*self.address, timeout=TIMEOUT)
        else:
            connection = self.start(path, body)
        with closing(connection):
            if body is None:
                target = path + ('?' + urlencode(query) if query else '')
                connection.request('GET', target)
            with connection.getresponse() as response:
                return response.status, json.load(response)

    def expect(self, path, body=None, *, query=None, status=200):
        actual, result = self.call(path, body, query=query)
        if actual != status:
            raise AssertionError(f'{path}: expected HTTP {status}, got {actual}: {result}')
        return result


class JoiningServer(ThreadingHTTPServer):
    daemon_threads = False


@contextmanager
def running(directory, events=None):
    rehearsal = build_rehearsal(directory, events=events)
    with JoiningServer(('127.0.0.1', 0), make_handler(rehearsal)) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05})
        thread.start()
        try:
            yield rehearsal, Api(server.server_address)
        finally:
            server.shutdown()
            thread.join()


class Gate:
    def __init__(self):
        self.arrived = threading.Event()
        self.release = threading.Event()

    def pause(self):
        self.arrived.set()
        if not self.release.wait(TIMEOUT):
            raise TimeoutError('fixture did not release the request')

    def wait(self):
        if not self.arrived.wait(TIMEOUT):
            raise TimeoutError('request did not reach the fixture boundary')


def revise_and_proof(api, cues=None):
    revision = api.expect('/revise', sample_cues() if cues is None else cues)
    proof = api.expect('/proof', {'revision_id': revision['revision_id']})
    return revision, proof


def publish_proof(api, proof):
    return api.expect('/publish', {'revision_id': proof['revision_id'], 'confirmation': proof['confirmation']})


def show_args(op_id, screen_id, edition, position):
    return {
        'op_id': op_id, 'scene_id': SCENE, 'screen_id': screen_id,
        'edition_id': edition['edition_id'], 'position': position,
    }


def capture_args(capture_id):
    return {'capture_id': capture_id, 'scene_id': SCENE, 'left_screen': LEFT, 'right_screen': RIGHT}


def scenario(case_id, *, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    result = {
        'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': code_paths, 'oracle': oracle,
    }
    print('POINTWISE_SCENARIO ' + json.dumps(result, ensure_ascii=True, sort_keys=True))


class RehearsalTest(unittest.TestCase):
    seed_on_start = True

    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.servers = self.enterContext(ExitStack())
        self.handlers = {}
        self.reopen()
        if self.seed_on_start:
            self.api.expect('/seed', {})

    def dispatch_event(self, event, details):
        handler = self.handlers.get(event)
        if handler is not None:
            handler(details)

    def reopen(self):
        self.servers.close()
        self.app, self.api = self.servers.enter_context(running(self.directory, self.dispatch_event))

    def edition(self, cues=None):
        _, proof = revise_and_proof(self.api, cues)
        return publish_proof(self.api, proof)

    def show(self, op_id, screen_id, edition, position):
        return self.api.expect('/show', show_args(op_id, screen_id, edition, position))

    def view(self, screen_id, status=200):
        return self.api.expect('/view', query={'scene_id': SCENE, 'screen_id': screen_id}, status=status)

    def start_pair(self):
        self.original_edition = self.edition()
        left = self.show('initial-left', LEFT, self.original_edition, 0)
        right = self.show('initial-right', RIGHT, self.original_edition, 0)
        return left, right
