"""Производные зашифрованные векторы и ограниченная очередь внутри профиля."""
import hashlib
import hmac
import json
import math
from pathlib import Path
import shutil
import sqlite3
import struct
import time

from cryptography.fernet import InvalidToken
from archive_search import normalize

QUEUE_LIMIT = 512
BATCH_SOURCES = 2
DISCOVERY_WINDOW = 64
INDEX_VERSION = 2
MAX_TEXT = 16384
MAX_CHUNKS = 32


def passages(text):
    return [text[start:start+700] for start in range(0, min(len(text), MAX_TEXT), 560)][:MAX_CHUNKS] or ['']


class SearchIndexManager:
    def __init__(self, store, encoder):
        self.store, self.db, self.archive, self.encoder = store, store.db, store.archive, encoder
        self.model_id = encoder.model_id
        self.db.executescript(f'''
          CREATE TABLE IF NOT EXISTS js_documents(
            version INTEGER PRIMARY KEY,scope BLOB NOT NULL,model TEXT NOT NULL,
            digest TEXT NOT NULL,payload BLOB NOT NULL,expires INTEGER NOT NULL);
          CREATE INDEX IF NOT EXISTS js_documents_scope ON js_documents(scope,version);
          CREATE INDEX IF NOT EXISTS js_documents_expiry ON js_documents(expires);
          CREATE INDEX IF NOT EXISTS js_documents_scope_expiry ON js_documents(scope,expires);
          CREATE TABLE IF NOT EXISTS js_jobs(
            version INTEGER PRIMARY KEY,state TEXT NOT NULL DEFAULT 'PENDING',
            attempts INTEGER NOT NULL DEFAULT 0,due REAL NOT NULL DEFAULT 0,
            lease REAL NOT NULL DEFAULT 0,model TEXT NOT NULL DEFAULT '');
          CREATE INDEX IF NOT EXISTS js_jobs_due ON js_jobs(state,due,version);
          CREATE TABLE IF NOT EXISTS js_transcripts(version INTEGER PRIMARY KEY,data BLOB NOT NULL);
          CREATE TRIGGER IF NOT EXISTS js_source_insert AFTER INSERT ON ja_versions BEGIN
            INSERT OR IGNORE INTO js_jobs(version) SELECT NEW.id
              WHERE (SELECT count(*) FROM js_jobs)<{QUEUE_LIMIT};
          END;
          CREATE TRIGGER IF NOT EXISTS js_source_change AFTER UPDATE OF data,availability ON ja_versions BEGIN
            DELETE FROM js_documents WHERE version=NEW.id;
            DELETE FROM js_jobs WHERE version=NEW.id;
            INSERT OR IGNORE INTO js_jobs(version) SELECT NEW.id
              WHERE (SELECT count(*) FROM js_jobs)<{QUEUE_LIMIT};
          END;
          CREATE TRIGGER IF NOT EXISTS js_source_remove AFTER DELETE ON ja_versions BEGIN
            DELETE FROM js_documents WHERE version=OLD.id;
            DELETE FROM js_jobs WHERE version=OLD.id;
            DELETE FROM js_transcripts WHERE version=OLD.id;
          END;
          CREATE TRIGGER IF NOT EXISTS js_transcript_insert AFTER INSERT ON js_transcripts BEGIN
            DELETE FROM js_documents WHERE version=NEW.version;
            DELETE FROM js_jobs WHERE version=NEW.version;
            INSERT OR IGNORE INTO js_jobs(version) SELECT NEW.version
              WHERE (SELECT count(*) FROM js_jobs)<{QUEUE_LIMIT};
          END;
          CREATE TRIGGER IF NOT EXISTS js_transcript_change AFTER UPDATE ON js_transcripts BEGIN
            DELETE FROM js_documents WHERE version=NEW.version;
            DELETE FROM js_jobs WHERE version=NEW.version;
            INSERT OR IGNORE INTO js_jobs(version) SELECT NEW.version
              WHERE (SELECT count(*) FROM js_jobs)<{QUEUE_LIMIT};
          END;
        ''')
        with self.db:
            previous = store.get('js_model')
            if previous != self.model_id or store.get('js_rebuild_requested'):
                self.db.execute('DELETE FROM js_documents')
                self.db.execute('DELETE FROM js_jobs')
                store.put(self.model_id, 'js_model')
                store.put(0, 'js_cursor')
                store.put(False,'js_discovered')
                store.put('REBUILD_REQUIRED' if previous else 'BUILDING', 'js_state')
                store.forget('js_rebuild_requested')

    def owner(self):
        return self.store.get('owner')

    def read_source(self, version, now=None):
        """Проверяет HMAC-связи исходной записи до использования её текста."""
        now = time.time() if now is None else now
        row = self.db.execute('''SELECT m.id,m.scope,m.identity,m.retain_until,m.latest,m.deleted,
            m.observation,v.revision,v.data,v.availability,t.data
            FROM ja_versions v JOIN ja_messages m ON m.id=v.msg
            LEFT JOIN js_transcripts t ON t.version=v.id WHERE v.id=? AND m.retain_until>?''',
                              (version, now)).fetchone()
        if not row or row[9] == 'restricted':
            return None
        try:
            ident, scope, identity, deadline, latest, deleted, observation, revision, blob, availability, transcript = row
            data = self.store.unpack(blob)
            owner, chat, cid, mid = self.owner(), data['chat_id'], data['business_connection_id'], data['message_id']
            if not owner or not self.archive.access.allowed(owner, chat):
                return None
            expected = self.store.index(('ja_message', owner, cid, chat, mid))
            if not hmac.compare_digest(identity, expected) or not hmac.compare_digest(scope, self.archive.scope(owner, chat)):
                return None
            original = {k:v for k,v in data.items() if k != 'text_entities' or v}
            if not hmac.compare_digest(revision, self.store.index(('ja_version',json.dumps(original,sort_keys=True)))):
                return None
            observed = self.store.unpack(observation)
            if any(observed.get(k) != data.get(k) for k in ('chat_id','business_connection_id','message_id')):
                return None
            if data.get('message_text') is None or data.get('is_ephemeral'):
                return None
            transcription = None
            if transcript:
                value = self.store.unpack(transcript)
                if (value.get('owner') != owner or value.get('version') != version
                        or value.get('revision') != revision.hex()):
                    return None
                transcription = value['text']
            semantic='\n'.join(v for v in (data.get('message_text'),transcription) if v)
            # Автор/тип медиа — поля источника, а не лексическое доказательство
            # по произвольному запросу. Поиск имени файла остаётся доступным.
            raw = '\n'.join(v for v in (semantic,data.get('file_name')) if v)
            fingerprint = hashlib.sha256(blob + (transcript or b'')).hexdigest()
            return dict(version=version,ident=ident,scope=scope.hex(),identity=identity.hex(),revision=revision.hex(),
                        digest=fingerprint,expires=deadline,owner=owner,chat=chat,latest=latest,deleted=bool(deleted),
                        data=data,availability=availability,asr_quality=value.get('quality') if transcript else None,transcript=transcription,text=raw[:MAX_TEXT],
                        semantic_text=semantic[:MAX_TEXT],
                        truncated=len(raw)>MAX_TEXT,folded=normalize(raw[:MAX_TEXT]))
        except (InvalidToken, ValueError, KeyError, TypeError, json.JSONDecodeError):
            return None

    def record_transcript(self, owner, message, text, quality, now, *, normalized=None):
        if owner != self.owner() or not isinstance(text,str) or not text.strip() or len(text)>MAX_TEXT:
            return False
        identity = self.store.index(('ja_message',owner,message['business_connection_id'],message['chat']['id'],message['message_id']))
        row = self.db.execute('SELECT latest FROM ja_messages WHERE identity=?',(identity,)).fetchone()
        if not row:
            return False
        source = self.read_source(row[0], now)
        if not source or source['data'].get('media_type') not in ('voice','audio','video_note'):
            return False
        media = message.get(source['data']['media_type']) or {}
        if not media.get('file_id') or source['data'].get('file_id') != media['file_id']:
            return False
        value = dict(owner=owner,version=row[0],revision=source['revision'],text=text,quality=quality)
        if normalized is not None and normalized!=text:
            if not isinstance(normalized,str) or not normalized.strip() or len(normalized)>MAX_TEXT:return False
            value['normalized']=normalized
        self.db.execute('INSERT INTO js_transcripts VALUES (?,?) ON CONFLICT(version) DO UPDATE SET data=excluded.data',
                        (row[0],self.store.pack(value)))
        return True

    def access_changed(self):
        for (scope,) in self.db.execute('SELECT DISTINCT scope FROM js_documents').fetchall():
            if not self.archive.access.allowed_scope(scope):
                self.db.execute('DELETE FROM js_documents WHERE scope=?',(scope,))
                self.db.execute('DELETE FROM js_jobs WHERE version IN (SELECT v.id FROM ja_versions v JOIN ja_messages m ON m.id=v.msg WHERE m.scope=?)',(scope,))
        self.store.put(0,'js_cursor')
        self.store.put(False,'js_discovered')

    def rebuild(self):
        with self.db:
            self.db.execute('DELETE FROM js_documents')
            self.db.execute('DELETE FROM js_jobs')
            self.store.put(0,'js_cursor')
            self.store.put(False,'js_discovered')
            self.store.put('BUILDING','js_state')

    def discover(self, now):
        remaining = QUEUE_LIMIT-self.db.execute('SELECT count(*) FROM js_jobs').fetchone()[0]
        if remaining <= 0:
            return
        cursor = self.store.get('js_cursor') or 0
        rows = self.db.execute('SELECT id FROM ja_versions WHERE id>? ORDER BY id LIMIT ?',
                               (cursor,min(DISCOVERY_WINDOW,remaining))).fetchall()
        for (version,) in rows:
            cursor = version
            if not self.db.execute('SELECT 1 FROM js_documents WHERE version=? AND model=?',(version,self.model_id)).fetchone():
                self.db.execute('INSERT OR IGNORE INTO js_jobs(version) VALUES (?)',(version,))
        self.store.put(cursor,'js_cursor')
        self.store.put(len(rows)<min(DISCOVERY_WINDOW,remaining),'js_discovered')

    def claim(self, now=None):
        now = time.time() if now is None else now
        with self.db:
            self.db.execute('DELETE FROM js_documents WHERE expires<=?',(now,))
            self.db.execute("UPDATE js_jobs SET state=CASE WHEN attempts>=3 THEN 'FAILED' ELSE 'RETRY' END,lease=0 WHERE state='RUNNING' AND lease<=?",(now,))
            self.discover(now)
            jobs = self.db.execute("SELECT version,attempts FROM js_jobs WHERE state IN ('PENDING','RETRY') AND due<=? ORDER BY version LIMIT ?",(now,BATCH_SOURCES)).fetchall()
            result = []
            for version, attempts in jobs:
                source = self.read_source(version,now)
                if not source or not source['text'].strip():
                    self.db.execute('DELETE FROM js_jobs WHERE version=?',(version,))
                    self.db.execute('DELETE FROM js_documents WHERE version=?',(version,))
                    continue
                # Безопасный запас диска до увеличения производного индекса.
                path = self.db.execute('PRAGMA database_list').fetchone()[2]
                if path and shutil.disk_usage(Path(path).parent).free < 128*1024**2:
                    self.fail(version,'LOW_DISK',now)
                    continue
                lease = now+300
                self.db.execute("UPDATE js_jobs SET state='RUNNING',attempts=attempts+1,lease=?,model=? WHERE version=?",(lease,self.model_id,version))
                source.update(lease=lease,chunks=passages(source['semantic_text']))
                result.append(source)
            if result:self.store.put('BUILDING','js_state')
            return result

    def fail(self, version, reason, now=None):
        now = time.time() if now is None else now
        self.db.execute("UPDATE js_jobs SET state=CASE WHEN attempts>=3 THEN 'FAILED' ELSE 'RETRY' END,due=?,lease=0 WHERE version=?",(now+min(300,15*2**min(4,self.db.execute('SELECT attempts FROM js_jobs WHERE version=?',(version,)).fetchone()[0])),version))
        self.store.put(reason,'js_error')
        # Ограниченная очередь включает FAILED; ручной rebuild повторяет попытки.

    def complete(self, source, vectors, now=None):
        import numpy as np
        now = time.time() if now is None else now
        with self.db:
            job = self.db.execute('SELECT state,lease,model FROM js_jobs WHERE version=?',(source['version'],)).fetchone()
            current = self.read_source(source['version'],now)
            if not job or job != ('RUNNING',source['lease'],self.model_id):
                return False
            if not current or current['digest'] != source['digest'] or self.model_id != self.encoder.model_id:
                self.db.execute("UPDATE js_jobs SET state='PENDING',lease=0,attempts=0 WHERE version=?",(source['version'],))
                return False
            vectors = np.asarray(vectors,dtype='<f4')
            if vectors.ndim != 2 or vectors.shape != (len(source['chunks']),self.encoder.dimension) or not np.isfinite(vectors).all():
                self.fail(source['version'],'VECTOR_INVALID',now)
                return False
            meta = {k:v for k,v in current.items() if k != 'data'}
            meta.update(schema=INDEX_VERSION,model=self.model_id,dimension=self.encoder.dimension,
                        chunks=len(vectors),data={k:current['data'].get(k) for k in ('chat_id','sender_id','sent_at','edited_at','media_type','is_edited','file_name','text_entities')})
            header = json.dumps(meta,ensure_ascii=False,separators=(',',':')).encode()
            payload = self.store.cipher.encrypt(struct.pack('<I',len(header))+header+vectors.tobytes())
            self.db.execute('INSERT OR REPLACE INTO js_documents VALUES (?,?,?,?,?,?)',
                            (source['version'],bytes.fromhex(source['scope']),self.model_id,current['digest'],payload,current['expires']))
            self.db.execute('DELETE FROM js_jobs WHERE version=?',(source['version'],))
            self.store.forget('js_error')
            self.store.put(now,'js_updated')
            return True

    def decode(self, row, now, *, owner=None, scope_allowed=None):
        """Сверка зашифрованного envelope с актуальным источником до ранжирования."""
        import numpy as np
        version, scope, model, digest, payload, expires, identity, revision, blob, transcript, current_deadline, availability, latest, deleted = row
        if model != self.model_id or expires <= now or current_deadline <= now or availability == 'restricted':
            return None
        owner=self.owner() if owner is None else owner
        if scope_allowed is False or scope_allowed is None and not self.archive.access.allowed_scope(scope):
            return None
        raw = self.store.cipher.decrypt(payload)
        if len(raw)<4:raise ValueError('INDEX_HEADER')
        size = struct.unpack('<I',raw[:4])[0]
        if not 2<=size<=min(200000,len(raw)-4):
            raise ValueError('INDEX_HEADER')
        meta = json.loads(raw[4:4+size])
        if not isinstance(meta,dict):raise ValueError('INDEX_HEADER')
        if (meta.get('schema') != INDEX_VERSION or meta.get('owner') != owner or meta.get('version') != version
                or meta.get('model') != self.model_id or meta.get('dimension') != self.encoder.dimension
                or meta.get('scope') != scope.hex() or meta.get('identity') != identity.hex()
                or meta.get('revision') != revision.hex() or meta.get('digest') != digest
                or digest != hashlib.sha256(blob+(transcript or b'')).hexdigest()
                or not hmac.compare_digest(scope,self.archive.scope(owner,meta['chat']))):
            raise ValueError('INDEX_BINDING')
        if scope_allowed is None and not self.archive.access.allowed(owner,meta['chat']):
            return None
        vectors = np.frombuffer(raw[4+size:],dtype='<f4')
        chunks = meta.get('chunks',0)
        if not 1 <= chunks <= MAX_CHUNKS or vectors.size != chunks*self.encoder.dimension or not np.isfinite(vectors).all():
            raise ValueError('INDEX_VECTOR')
        meta.update(latest=latest,deleted=bool(deleted),availability=availability,expires=min(expires,current_deadline))
        # Совместимо с уже построенным V2: векторы content-only не меняются,
        # старые text/folded с именем автора не повышаются в protected exact.
        if not isinstance(meta.get('semantic_text'),str):raise ValueError('INDEX_TEXT')
        meta['text']='\n'.join(v for v in (meta['semantic_text'],meta['data'].get('file_name')) if v)[:MAX_TEXT]
        meta['folded']=normalize(meta['text'])
        return meta,vectors.reshape(chunks,self.encoder.dimension)

    def rows(self, now):
        return self.db.execute('''SELECT d.version,d.scope,d.model,d.digest,d.payload,d.expires,
          m.identity,v.revision,v.data,t.data,m.retain_until,v.availability,m.latest,m.deleted
          FROM js_documents d JOIN ja_versions v ON v.id=d.version JOIN ja_messages m ON m.id=v.msg
          LEFT JOIN js_transcripts t ON t.version=v.id
          WHERE d.expires>? AND m.retain_until>? ORDER BY d.version''',(now,now))

    def diagnostics(self, owner):
        if self.owner() != owner:
            return {'state':'ERROR'}
        allowed = []
        for (scope,) in self.db.execute('SELECT DISTINCT scope FROM ja_messages'):
            if self.archive.access.allowed_scope(scope):
                allowed.append(scope)
        if not allowed:
            return dict(state='READY',indexed=0,pending=0,failed=0,model=self.encoder.spec['id'],version=INDEX_VERSION)
        marks = ','.join('?' for _ in allowed)
        indexed = self.db.execute(f'SELECT count(*) FROM js_documents WHERE scope IN ({marks}) AND expires>?',[*allowed,time.time()]).fetchone()[0]
        pending = self.db.execute(f'''SELECT count(*) FROM js_jobs j JOIN ja_versions v ON v.id=j.version
            JOIN ja_messages m ON m.id=v.msg WHERE m.scope IN ({marks}) AND m.retain_until>? AND j.state!='FAILED' ''',[*allowed,time.time()]).fetchone()[0]
        failed = self.db.execute(f'''SELECT count(*) FROM js_jobs j JOIN ja_versions v ON v.id=j.version
            JOIN ja_messages m ON m.id=v.msg WHERE m.scope IN ({marks}) AND m.retain_until>? AND j.state='FAILED' ''',[*allowed,time.time()]).fetchone()[0]
        missing = not all((self.encoder.folder/name).is_file() for name in ('model.onnx','tokenizer.json')) if hasattr(self.encoder,'folder') else False
        incomplete=pending or not self.store.get('js_discovered')
        state = ('MODEL_UNAVAILABLE' if missing or getattr(self.encoder,'failure',None) else
                 'DEGRADED' if failed or self.store.get('js_error') else
                 'REBUILD_REQUIRED' if self.store.get('js_state')=='REBUILD_REQUIRED' else
                 'PARTIAL' if incomplete and indexed else 'BUILDING' if incomplete else 'READY')
        return dict(state=state,indexed=indexed,pending=pending,failed=failed,model=self.encoder.spec['id'],version=INDEX_VERSION,
                    updated_at=self.store.get('js_updated'))
