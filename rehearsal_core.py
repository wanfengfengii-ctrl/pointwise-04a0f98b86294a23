import json
import sqlite3
from contextlib import contextmanager


class Problem(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def require_fields(value, required, optional=()):
    if not isinstance(value, dict):
        raise Problem(400, 'invalid_fields', '需要一个对象')
    missing = set(required) - value.keys()
    extra = value.keys() - set(required) - set(optional)
    if missing or extra:
        raise Problem(400, 'invalid_fields', '缺少字段 %s，额外字段 %s' % (sorted(missing), sorted(extra)))
    return value


def identifier(value, field):
    if not isinstance(value, str) or not value or value.strip() != value:
        raise Problem(400, 'invalid_identifier', f'{field} 需要非空标识')
    try:
        value.encode('utf-8')
    except UnicodeError as error:
        raise Problem(400, 'invalid_identifier', f'{field} 需要有效的 Unicode') from error
    return value


def positive_number(value, field):
    if type(value) is not int or value <= 0:
        raise Problem(400, 'invalid_number', f'{field} 需要正整数')
    return value


def json_text(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


class Database:
    def __init__(self, path):
        self.path = path
        with self.connect() as connection:
            connection.execute('PRAGMA journal_mode = WAL').fetchone()

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, isolation_level=None, timeout=5)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute('PRAGMA foreign_keys = ON')
            yield connection
        finally:
            connection.close()

    def initialize(self, schema):
        with self.connect() as connection:
            connection.executescript(schema)

    @contextmanager
    def read(self, connection=None):
        if connection is not None:
            yield connection
        else:
            with self.connect() as opened:
                yield opened

    @contextmanager
    def write(self, connection=None):
        if connection is not None:
            yield connection
            return
        with self.connect() as opened:
            opened.execute('BEGIN IMMEDIATE')
            try:
                yield opened
                opened.commit()
            except BaseException:
                opened.rollback()
                raise
