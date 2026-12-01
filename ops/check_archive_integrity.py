"""Read-only archive consistency audit. Output contains counters/codes, never content."""
import argparse
import base64
import hashlib
import hmac
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dialog_archive import DialogArchive


def audit_archive(archive, *, limit=100000, check_media=False):
    if type(limit) is not int or not 1 <= limit <= 100000:
        raise ValueError('Invalid audit limit')
    db = archive.db
    issues = Counter()
    checked = Counter()
    messages = db.execute('SELECT count(*) FROM ja_messages').fetchone()[0]
    versions = db.execute('SELECT count(*) FROM ja_versions').fetchone()[0]
    if db.execute('PRAGMA quick_check(1)').fetchone() != ('ok',):
        issues['SQLITE_CHECK_FAILED'] += 1
    for ident, latest, latest_at, deleted in db.execute(
            'SELECT id,latest,latest_at,deleted FROM ja_messages ORDER BY id LIMIT ?', (limit,)):
        checked['messages'] += 1
        try:
            observation = archive.observation(ident)
            if bool(deleted) != (observation.get('deletion_observed_at') is not None):
                issues['DELETION_STATE_MISMATCH'] += 1
            if latest is None:
                if not deleted:
                    issues['LIVE_MESSAGE_WITHOUT_VERSION'] += 1
                continue
            parent = db.execute('SELECT msg FROM ja_versions WHERE id=?', (latest,)).fetchone()
            if parent is None:
                issues['LATEST_VERSION_MISSING'] += 1
            elif parent[0] != ident:
                issues['LATEST_PARENT_MISMATCH'] += 1
            else:
                data = archive.version(latest, message=ident)
                if latest_at != (data.get('edited_at') or data['sent_at']):
                    issues['LATEST_TIME_MISMATCH'] += 1
        except (sqlite3.DataError, InvalidToken, ValueError, TypeError, KeyError):
            issues['MESSAGE_IDENTITY_INVALID'] += 1
    for ident, state, size, has_digest in db.execute('''
            SELECT id,availability,COALESCE(length(media),0),digest IS NOT NULL
            FROM ja_versions ORDER BY id LIMIT ?''', (limit,)):
        checked['versions'] += 1
        try:
            data = archive.version(ident)
            if data is None:
                issues['ORPHAN_VERSION'] += 1
                continue
            if state == 'stored':
                if not size or not has_digest:
                    issues['MEDIA_FIELDS_MISSING'] += 1
                elif size > 32 * 1024 * 1024:
                    issues['MEDIA_AUDIT_SIZE_LIMIT'] += 1
                elif check_media:
                    archive.open_media(ident)
                    checked['attachments'] += 1
            elif size:
                issues['UNEXPECTED_MEDIA_STATE'] += 1
        except (sqlite3.DataError, InvalidToken, ValueError, TypeError, KeyError):
            issues['VERSION_OR_MEDIA_INTEGRITY_INVALID'] += 1
    for code, sql in (
        ('ORPHAN_QUEUE_TAG', 'SELECT count(*) FROM ja_queue t LEFT JOIN queue q ON q.id=t.id WHERE q.id IS NULL'),
        ('QUEUE_VERSION_MISSING', '''SELECT count(*) FROM ja_queue t LEFT JOIN ja_versions v ON v.id=t.version
                                   WHERE t.version IS NOT NULL AND v.id IS NULL'''),
        ('QUEUE_SCOPE_MISMATCH', '''SELECT count(*) FROM ja_queue t JOIN ja_versions v ON v.id=t.version
                                  JOIN ja_messages m ON m.id=v.msg WHERE t.scope<>m.scope'''),
    ):
        count = db.execute(sql).fetchone()[0]
        if count:
            issues[code] = count
    complete = messages <= limit and versions <= limit
    return {'format': 1, 'read_only': True, 'complete': complete,
            'status': 'FAIL' if issues else 'PASS' if complete else 'INCOMPLETE',
            'total_messages': messages, 'total_versions': versions,
            'checked': dict(checked), 'issues': dict(sorted(issues.items())),
            'media_bytes_verified': bool(check_media)}


class ReadOnlyStore:
    def __init__(self, db, key):
        self.db, self.cipher = db, Fernet(key)
        self.index_key = hmac.digest(base64.urlsafe_b64decode(key), b'index-v1', 'sha256')

    def index(self, args):
        return hmac.digest(self.index_key, json.dumps(args).encode(), hashlib.sha256)

    def unpack(self, blob):
        return json.loads(self.cipher.decrypt(blob))

    def get(self, *args):
        row = self.db.execute('SELECT v FROM state WHERE k=?', (self.index(args),)).fetchone()
        return self.unpack(row[0]) if row else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--key-file', type=Path, required=True)
    parser.add_argument('--limit', type=int, default=100000)
    parser.add_argument('--check-media', action='store_true')
    args = parser.parse_args()
    db = None
    try:
        if args.key_file.stat().st_size > 128:
            raise ValueError('Invalid key size')
        key = args.key_file.read_bytes()
        db = sqlite3.connect(args.database.resolve().as_uri()+'?mode=ro', uri=True, timeout=1)
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        # Skip Store/DialogArchive constructors: they create tables and migrate data.
        archive = DialogArchive.__new__(DialogArchive)
        archive.store = ReadOnlyStore(db, key)
        archive.db = db
        owner = archive.store.get('owner')
        if type(owner) is not int or owner <= 0:
            raise ValueError('Owner not bound')
        result = audit_archive(archive, limit=args.limit, check_media=args.check_media)
        print(json.dumps(result, sort_keys=True))
        return 0 if result['status'] == 'PASS' else 1
    except (OSError, sqlite3.Error, InvalidToken, ValueError, TypeError, KeyError):
        print(json.dumps({'status': 'ERROR', 'code': 'ARCHIVE_AUDIT_UNAVAILABLE'}))
        return 2
    finally:
        if db is not None:
            db.close()


if __name__ == '__main__':
    raise SystemExit(main())
