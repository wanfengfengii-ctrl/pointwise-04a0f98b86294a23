"""勘误办理：发行台登记/核回与现场裁决/首执。

两端各有独立 SQLite 库：发行台保存勘误登记与核回的首执，现场保存勘误
 dossier、受控牌实写记录与首执。发行台在登记时经 HTTP 把勘误案卷送到现场
 （peer），现场据此按真实旧任次裁决；发行台停机不影响现场首执。
"""
import http.client
import json
from dataclasses import dataclass

from rehearsal_core import Problem, identifier, json_text, positive_number, require_fields
from screen.placard import FIELDS, decode_text
from screen.session import resolve_screen

REGISTRATION_FIELDS = (
    'correction_id', 'scene_id', 'screen_id', 'initial_number', 'old_op_id', 'edition_id',
)
SYNC_FIELDS = REGISTRATION_FIELDS + ('target_text',)


class PeerUnavailable(Exception):
    """发行台无法经 HTTP 联系现场。"""


def coerce_registration(body):
    return {
        'correction_id': identifier(body['correction_id'], 'correction_id'),
        'scene_id': identifier(body['scene_id'], 'scene_id'),
        'screen_id': identifier(body['screen_id'], 'screen_id'),
        'initial_number': positive_number(body['initial_number'], 'initial_number'),
        'old_op_id': identifier(body['old_op_id'], 'old_op_id'),
        'edition_id': positive_number(body['edition_id'], 'edition_id'),
    }


def parse_registration(body):
    require_fields(body, REGISTRATION_FIELDS)
    return coerce_registration(body)


def receipt_from_action(action):
    """把装置实写记录转成勘误首执（办理号即勘误号）。"""
    return {
        'correction_id': action['op_id'],
        'scene_id': action['scene_id'],
        'screen_id': action['screen_id'],
        'base_number': action['base_number'],
        'number': action['number'],
        'edition_id': action['edition_id'],
        'changes': action['changes'],
    }


def status_envelope(correction_id, ready, missing):
    return {'correction_id': correction_id, 'ready': ready, 'missing': list(missing)}


def pending_envelope(record):
    if record.receipt is not None:
        return 200, {'correction_id': record.correction_id, 'receipt': record.receipt}
    missing = ['screen_receipt'] if record.ready else ['screen_ready']
    return 202, status_envelope(record.correction_id, record.ready, missing)


def resolve_placard_text(registry, edition, scene_id, screen_id):
    """从目标定稿中取出该屏同侧唯一的两栏牌面纯文本。"""
    side = resolve_screen(registry, scene_id, screen_id)
    candidates = []
    for frame in edition.frames.get(side, ()):
        try:
            decode_text(frame.text)
        except Problem:
            continue
        candidates.append(frame.text)
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise Problem(409, 'correction_target_invalid', '目标定稿在该屏没有两栏牌面')
    raise Problem(409, 'correction_target_ambiguous', '目标定稿在该屏存在多个两栏牌面')


def peer_call(base_url, method, path, *, body=None, query=None, timeout=8):
    """经 HTTP 调用对端服务，返回 (status, data)；连不上抛 PeerUnavailable。"""
    from urllib.parse import urlencode, urlsplit

    if not base_url:
        raise PeerUnavailable('未配置对端地址')
    parts = urlsplit(base_url)
    target = path
    if query:
        target += '?' + urlencode(query)
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=timeout)
    try:
        if body is None:
            connection.request(method, target)
        else:
            raw = json_text(body).encode('ascii')
            connection.request(method, target, raw, {'Content-Type': 'application/json'})
        with connection.getresponse() as response:
            raw_body = response.read()
        try:
            data = json.loads(raw_body.decode('utf-8')) if raw_body else {}
        except ValueError as error:
            raise PeerUnavailable('对端返回了非 JSON 响应') from error
        return response.status, data
    except (OSError, http.client.HTTPException) as error:
        raise PeerUnavailable(str(error)) from error
    finally:
        connection.close()


@dataclass(frozen=True)
class CorrectionRecord:
    correction_id: str
    scene_id: str
    screen_id: str
    initial_number: int
    old_op_id: str
    edition_id: int
    target_text: str | None
    target_values: dict | None
    params: str
    ready: bool
    receipt: dict | None


def _record(row):
    if row is None:
        return None
    target_values = json.loads(row['target_values']) if row['target_values'] is not None else None
    receipt = json.loads(row['receipt']) if row['receipt'] is not None else None
    return CorrectionRecord(
        row['correction_id'], row['scene_id'], row['screen_id'], row['initial_number'],
        row['old_op_id'], row['edition_id'], row['target_text'], target_values,
        row['params'], bool(row['ready']), receipt,
    )


class CorrectionStore:
    def __init__(self, database):
        self.database = database
        database.initialize('''
            CREATE TABLE IF NOT EXISTS corrections (
                correction_id TEXT PRIMARY KEY,
                scene_id TEXT NOT NULL,
                screen_id TEXT NOT NULL,
                initial_number INTEGER NOT NULL,
                old_op_id TEXT NOT NULL,
                edition_id INTEGER NOT NULL,
                target_text TEXT,
                target_values TEXT,
                params TEXT NOT NULL,
                ready INTEGER NOT NULL DEFAULT 0,
                receipt TEXT
            );
            CREATE INDEX IF NOT EXISTS corrections_by_screen
                ON corrections(scene_id, screen_id);
        ''')

    def register(self, params, *, target_text=None, target_values=None, ready=False):
        """登记办理号；同号同参复用，同号异参 409。"""
        canonical = json_text(params)
        with self.database.write() as db:
            db.execute('''
                INSERT INTO corrections(
                    correction_id, scene_id, screen_id, initial_number, old_op_id, edition_id,
                    target_text, target_values, params, ready)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(correction_id) DO NOTHING
            ''', (
                params['correction_id'], params['scene_id'], params['screen_id'],
                params['initial_number'], params['old_op_id'], params['edition_id'],
                target_text, json_text(target_values) if target_values is not None else None,
                canonical, 1 if ready else 0,
            ))
            row = db.execute('SELECT * FROM corrections WHERE correction_id=?',
                             (params['correction_id'],)).fetchone()
        record = _record(row)
        if record.params != canonical:
            raise Problem(409, 'correction_number_conflict', '勘误办理号已绑定其他参数')
        return record

    def read(self, correction_id, connection=None):
        with self.database.read(connection) as db:
            row = db.execute('SELECT * FROM corrections WHERE correction_id=?',
                             (correction_id,)).fetchone()
        return _record(row)

    def read_for_screen(self, scene_id, screen_id):
        with self.database.read() as db:
            row = db.execute(
                'SELECT * FROM corrections WHERE scene_id=? AND screen_id=? ORDER BY rowid DESC LIMIT 1',
                (scene_id, screen_id)).fetchone()
        return _record(row)

    def mark_ready(self, correction_id):
        with self.database.write() as db:
            db.execute('UPDATE corrections SET ready=1 WHERE correction_id=?', (correction_id,))

    def save_receipt(self, correction_id, receipt):
        with self.database.write() as db:
            row = db.execute('SELECT receipt FROM corrections WHERE correction_id=?',
                             (correction_id,)).fetchone()
            if row is None:
                raise Problem(404, 'unknown_correction', '勘误办理号不存在')
            if row['receipt'] is not None:
                saved = json.loads(row['receipt'])
                if saved != receipt:
                    raise Problem(409, 'correction_receipt_conflict', '同号首执内容不一致')
                return saved
            db.execute('UPDATE corrections SET receipt=? WHERE correction_id=?',
                       (json_text(receipt), correction_id))
            return receipt


# ---------------------------------------------------------------- 现场端

def field_sync(store, device, body):
    """发行台经 peer 送来勘误案卷；现场核对已装牌绑定后备案（幂等）。"""
    require_fields(body, SYNC_FIELDS)
    params = coerce_registration(body)
    target_text = identifier(body['target_text'], 'target_text')
    target_values = decode_text(target_text)
    scene_id, screen_id = params['scene_id'], params['screen_id']
    binding = device.installed(scene_id, screen_id)
    if binding is None:
        raise Problem(404, 'unknown_placard', '该屏未装妥两栏讲解牌')
    if binding.get('scene_id') != scene_id or binding.get('screen_id') != screen_id:
        raise Problem(409, 'correction_cross_wired', '勘误场次或屏与现场安装件不符')
    if binding.get('initial_number') != params['initial_number']:
        raise Problem(409, 'correction_cross_wired', '登记的初始实显任次与现场确认记录不符')
    if binding.get('old_op_id') != params['old_op_id']:
        raise Problem(409, 'correction_cross_wired', '登记的旧更新号与现场已备旧更新不符')
    record = store.register(params, target_text=target_text, target_values=target_values, ready=True)
    return pending_envelope(record)


def field_status(store, query):
    require_fields(query, ('correction_id',))
    correction_id = identifier(query['correction_id'], 'correction_id')
    record = store.read(correction_id)
    if record is None:
        raise Problem(404, 'unknown_correction', '勘误办理号不存在')
    return pending_envelope(record)


def field_apply(store, device, body):
    """现场办理勘误：按真实旧任次计算并执行准确改栏，首执只写一次。"""
    require_fields(body, ('correction_id', 'scene_id', 'screen_id'))
    correction_id = identifier(body['correction_id'], 'correction_id')
    scene_id = identifier(body['scene_id'], 'scene_id')
    screen_id = identifier(body['screen_id'], 'screen_id')

    record = store.read(correction_id)
    if record is None:
        raise Problem(404, 'unknown_correction', '勘误办理号不存在')
    if record.scene_id != scene_id or record.screen_id != screen_id:
        raise Problem(409, 'correction_number_conflict', '勘误号已绑定其他场次或屏（串件）')
    if record.receipt is not None:
        return 200, {'correction_id': correction_id, 'receipt': record.receipt}

    # 崩溃恢复：装置已有该办理号的首执记录而案卷尚未结清时，凭装置记录补领。
    existing = device.action(scene_id, screen_id, correction_id)
    if existing is not None:
        receipt = receipt_from_action(existing)
        store.save_receipt(correction_id, receipt)
        return 200, {'correction_id': correction_id, 'receipt': receipt}

    binding = device.installed(scene_id, screen_id)
    if binding is None:
        raise Problem(404, 'unknown_placard', '该屏未装妥两栏讲解牌')
    current = device.inspect(scene_id, screen_id)['current']
    old_action = device.action(scene_id, screen_id, record.old_op_id)

    if old_action is not None:
        # 旧更新已真实首显（回报可能缺失）：以旧面的实际任次为依据。
        if current['op_id'] != record.old_op_id or current['number'] != old_action['number']:
            raise Problem(409, 'correction_disqualified', '真实旧任次之后已有其他实写，失格')
    else:
        # 旧更新未首显：以已确认的初始实显任次为依据。
        if (current['op_id'] != binding.get('initial_op_id')
                or current['number'] != record.initial_number):
            raise Problem(409, 'correction_disqualified', '当前牌面不处于已确认初始任次，失格')

    target_values = record.target_values
    if target_values is None:
        target_values = decode_text(record.target_text)
    changes = []
    for field in FIELDS:
        old_value = current['values'][field]
        new_value = target_values[field]
        if old_value != new_value:
            changes.append({'field': field, 'from': old_value, 'to': new_value})

    try:
        action = device.apply(
            scene_id, screen_id, correction_id, record.edition_id, current['number'], changes)
    except Problem as error:
        # 并发同号首执的负者：装置已留下胜者记录，转复领同一份首执。
        if error.code in ('device_op_exists', 'device_mismatch'):
            winner = device.action(scene_id, screen_id, correction_id)
            if winner is not None:
                receipt = receipt_from_action(winner)
                store.save_receipt(correction_id, receipt)
                return 200, {'correction_id': correction_id, 'receipt': receipt}
        raise

    receipt = receipt_from_action(action)
    store.save_receipt(correction_id, receipt)
    return 200, {'correction_id': correction_id, 'receipt': receipt}


def controlled_show(store, device, body, *, ordinary_post):
    """受控牌的 /show：只接受已装旧更新的原参，其余换画无权替换。"""
    require_fields(body, ('op_id', 'scene_id', 'screen_id', 'edition_id', 'position'))
    op_id = identifier(body['op_id'], 'op_id')
    scene_id = identifier(body['scene_id'], 'scene_id')
    screen_id = identifier(body['screen_id'], 'screen_id')
    edition_id = positive_number(body['edition_id'], 'edition_id')
    from editorial.layout import position_number

    position = position_number(body['position'])

    binding = device.installed(scene_id, screen_id)
    if binding is None:
        # 非受控牌（对屏或普通场）：原换画接口照常。
        return ordinary_post(body)

    original = (
        binding['old_op_id'], binding['scene_id'], binding['screen_id'],
        binding['old_edition_id'], binding['position'],
    )
    incoming = (op_id, scene_id, screen_id, edition_id, position)
    if incoming != original:
        raise Problem(409, 'controlled_placard_locked', '受控讲解牌仅接受已装旧更新的原参')

    old_action = device.action(scene_id, screen_id, op_id)
    if old_action is not None:
        # 旧更新已成立的原执：同号原参复领其现场记录。
        return 200, old_action

    correction = store.read_for_screen(scene_id, screen_id)
    if correction is not None and correction.receipt is not None:
        raise Problem(409, 'old_update_disqualified', '勘误已首显，未实显的旧更新失去首次资格')
    if correction is not None and correction.ready:
        # 勘误已报妥待办：旧更新首次实显临时受阻，可稍后再试或改由勘误办结。
        return 202, {
            'op_id': op_id, 'scene_id': scene_id, 'screen_id': screen_id,
            'status': 'temporarily_blocked', 'correction_id': correction.correction_id,
            'reason': 'correction_pending',
        }

    # 勘误案卷尚未到达：按旧面批准的准确改栏执行旧更新首显。
    old_values = binding.get('old_values')
    if not isinstance(old_values, dict):
        raise Problem(409, 'old_update_unbound', '已装旧更新缺少批准旧面')
    current = device.inspect(scene_id, screen_id)['current']
    changes = []
    for field in FIELDS:
        if current['values'][field] != old_values[field]:
            changes.append({'field': field, 'from': current['values'][field], 'to': old_values[field]})
    record = device.apply(
        scene_id, screen_id, op_id, binding['old_edition_id'], current['number'], changes)
    return 200, record


# ---------------------------------------------------------------- 发行台端

def _sync_to_field(peer_url, params, target_text):
    return peer_call(peer_url, 'POST', '/internal/correction_dossier',
                     body=dict(params, target_text=target_text))


def issuer_get(store, query):
    require_fields(query, ('correction_id',))
    correction_id = identifier(query['correction_id'], 'correction_id')
    record = store.read(correction_id)
    if record is None:
        raise Problem(404, 'unknown_correction', '勘误办理号不存在')
    return pending_envelope(record)


def issuer_post(store, rehearsal, peer_url, body):
    params = parse_registration(body)
    correction_id = params['correction_id']
    existing = store.read(correction_id)

    if existing is not None and existing.params != json_text(params):
        raise Problem(409, 'correction_number_conflict', '勘误办理号已绑定其他参数')

    if existing is not None and existing.receipt is not None:
        return 200, {'correction_id': correction_id, 'receipt': existing.receipt}

    if existing is None:
        edition = rehearsal.releases.read_edition(params['edition_id'])
        if edition is None:
            raise Problem(404, 'unknown_edition', '目标定稿不存在')
        target_text = resolve_placard_text(
            rehearsal.registry, edition, params['scene_id'], params['screen_id'])
        target_values = decode_text(target_text)
        record = store.register(
            params, target_text=target_text, target_values=target_values, ready=False)
    else:
        target_text = existing.target_text
        target_values = existing.target_values
        record = existing

    # 同号同参续办/核回：经独立库的现场端同步案卷并领回首执。
    if peer_url and target_text is not None:
        try:
            status, data = _sync_to_field(peer_url, params, target_text)
        except PeerUnavailable:
            return pending_envelope(record)
        if status == 200 and data.get('receipt') is not None:
            receipt = data['receipt']
            store.mark_ready(correction_id)
            store.save_receipt(correction_id, receipt)
            return 200, {'correction_id': correction_id, 'receipt': receipt}
        if status == 202:
            store.mark_ready(correction_id)
            record = store.read(correction_id)
            return pending_envelope(record)
        # 现场明确拒绝（串件/失格/未知）：把现场错误原样上交。
        raise Problem(status if 400 <= status < 600 else 409,
                      data.get('error', 'correction_peer_rejected'),
                      data.get('message', '现场拒绝勘误办理'))

    return pending_envelope(record)
