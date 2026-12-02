"""Durable ingress, bounded account work, separate async delivery and file lanes.

SQLite connections belong to the thread that creates them. No SQLite transaction
or actor lock is held over a network await. The original synchronous handlers
remain usable for compatibility and offline regression tests.
"""
import asyncio
from collections import Counter, OrderedDict, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import functools
import hashlib
import json
import logging
import os
from pathlib import Path
import random
import resource
import shutil
import signal
import sqlite3
import threading
import time

from archive_media import MAX_FILE
from dialog_archive import MAX_MEDIA, is_ephemeral
from journal_accounts import Accounts
from journal_access import valid_connection


@dataclass
class Config:
    workers: int = 4
    senders: int = 8
    exporters: int = 2
    media: int = 2
    inbox_count: int = 10000
    inbox_bytes: int = 32 * 1024 * 1024
    inbox_ttl: int = 86400
    poll_timeout: int = 20

    @classmethod
    def environment(cls):
        obj = cls()
        for name in obj.__dataclass_fields__:
            value = int(os.environ.get('JOURNAL_' + name.upper(), getattr(obj, name)))
            if not 1 <= value <= (128 * 1024 * 1024 if name == 'inbox_bytes' else 100000 if name == 'inbox_count' else 86400 if name == 'inbox_ttl' else 32 if name in ('workers', 'senders', 'exporters', 'media') else 25):
                raise ValueError('Invalid Journal configuration: ' + name)
            setattr(obj, name, value)
        return obj


class Metrics:
    def __init__(self):
        self.counts = Counter()
        self.queues = {}
        self.values = defaultdict(lambda: deque(maxlen=2048))
        self.lock = threading.Lock()

    def count(self, name, amount=1):
        with self.lock:
            self.counts[name] += amount

    def sample(self, name, value):
        with self.lock:
            self.values[name].append(value)

    def snapshot(self):
        with self.lock:
            result = {'counts': dict(self.counts), 'latency': {}}
            for name, values in self.values.items():
                data = sorted(values)
                result['latency'][name] = {f'p{p}': data[min(len(data)-1, int((len(data)-1)*p/100))]
                                           for p in (50, 95, 99)}
            result['outbox'] = {'count': sum(v[0] for v in self.queues.values()),
                                'oldest_created': min((v[1] for v in self.queues.values() if v[0]),default=None)}
            return result


def minimize(value):
    """Never spool protected bytes, captions or nested protected file identifiers."""
    if isinstance(value, list):
        return [minimize(item) for item in value]
    if not isinstance(value, dict):
        return value
    if is_ephemeral(value) or value.get('has_protected_content') or (value.get('chat') or {}).get('has_protected_content'):
        safe = {k: minimize(v) for k, v in value.items() if k in (
            'message_id', 'business_connection_id', 'chat', 'from', 'date', 'edit_date',
            'ttl_seconds', 'has_protected_content', 'is_ephemeral', 'ephemeral_message_id')}
        safe.update({k: [] if k == 'photo' else {} for k in value if k in ('photo','video','video_note','voice','audio','document','animation','sticker')})
        return safe
    return {k: minimize(v) for k, v in value.items() if k not in ('thumbnail', 'thumb')}


class WorkerProfiles:
    """LRU inside a single executor thread; never shares a connection across threads."""
    def __init__(self, runtime):
        self.runtime = runtime
        self.local = threading.local()
        self.all_caches = []
        self.cache_lock = threading.Lock()

    def get(self, owner):
        cache = getattr(self.local, 'cache', None)
        if cache is None:
            self.local.cache = cache = OrderedDict()
            with self.cache_lock:
                self.all_caches.append(cache)
        if owner not in cache:
            if len(cache) >= 4:
                _, previous = cache.popitem(last=False)
                previous.close()
            r = self.runtime
            path = r.path if owner == r.primary_owner else r.path.parent / f'accounts-{r.bot_id}' / f'journal-{r.bot_id}-{owner}.sqlite3'
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            # Registered profiles must already exist, except their durable first-message task.
            if not path.exists() and owner in r.existing_owners:
                raise RuntimeError('Registered account database missing')
            key = r.key if owner == r.primary_owner else r.bot.key_for(f'{r.bot_id}-{owner}', path)
            diagnostics = r.bot.Diagnostics.from_file(r.path.parent / '.journal-debug-chat') if owner == r.primary_owner and threading.current_thread().name.startswith('journal-primary') else None
            account = r.bot.open_profile(path, key, diagnostics, r.probe_fetch if diagnostics else None)
            store = account.store
            store.voice.root = r.path.parent
            if store.get('owner') not in (None, owner):
                account.close()
                raise RuntimeError('Account owner mismatch')
            with store.db:
                if store.get('owner') is None:
                    store.put(owner, 'owner')
            store.db.executescript('''
                CREATE TABLE IF NOT EXISTS jr_priority(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL, created REAL NOT NULL);
                CREATE TRIGGER IF NOT EXISTS jr_priority_remove AFTER DELETE ON queue
                  BEGIN DELETE FROM jr_priority WHERE id=OLD.id; END;
            ''')
            cache[owner] = account
        cache.move_to_end(owner)
        return cache[owner]

    def invoke(self, owner, operation, *args):
        account=self.get(owner)
        account.store.voice.provider_state=self.runtime.voice.ready()
        return operation(account, *args)

    def close_local(self):
        cache = getattr(self.local, 'cache', {})
        for account in cache.values():
            account.close()
        cache.clear()


class Runtime:
    def __init__(self, bot, path, key, bot_id, transport, config=None, probe_fetch=None):
        self.bot, self.path, self.key, self.bot_id = bot, Path(path), key, bot_id
        self.api, self.config = transport, config or Config()
        self.metrics = transport.metrics
        self.probe_fetch = probe_fetch
        self.command_menu = None
        self.db = sqlite3.connect(self.path, timeout=5)
        self.central = bot.Store(self.db, key)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA busy_timeout=5000')
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS journal_accounts(user_id INTEGER PRIMARY KEY,next_tick INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS journal_connections(connection BLOB PRIMARY KEY,user_id INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS jr_inbox(id INTEGER PRIMARY KEY, data BLOB NOT NULL, received REAL NOT NULL,
                expires REAL NOT NULL, owner INTEGER, lane BLOB NOT NULL, scope BLOB, control INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0);
            CREATE INDEX IF NOT EXISTS jr_inbox_owner ON jr_inbox(owner,id);
            CREATE INDEX IF NOT EXISTS jr_inbox_lane ON jr_inbox(lane,id);
            CREATE INDEX IF NOT EXISTS jr_inbox_scope ON jr_inbox(scope,control);
            CREATE INDEX IF NOT EXISTS jr_inbox_due ON jr_inbox(due,id);
        ''')
        self.primary_owner = self.central.get('owner')
        if self.primary_owner:
            with self.db:
                self.db.execute('INSERT OR IGNORE INTO journal_accounts VALUES (?,0)', (self.primary_owner,))
        self.existing_owners = {row[0] for row in self.db.execute('SELECT user_id FROM journal_accounts')}
        # An account first registered in the ingress transaction may not have created its DB yet.
        self.existing_owners -= {row[0] for row in self.db.execute('SELECT DISTINCT owner FROM jr_inbox WHERE owner IS NOT NULL')}
        self.profiles = WorkerProfiles(self)
        self.pool = ThreadPoolExecutor(max_workers=self.config.workers, thread_name_prefix='journal-account')
        self.primary_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='journal-primary')
        self.export_pools = [ThreadPoolExecutor(max_workers=1, thread_name_prefix='journal-export') for _ in range(self.config.exporters)]
        self.tasks = set()
        self.handling, self.sending, self.downloading = set(), set(), set()
        self.owner_locks = defaultdict(asyncio.Lock)
        self.send_after = defaultdict(float)
        self.idle_until = defaultdict(float)
        self.maintenance_after = defaultdict(float)
        self.cleanup_after = defaultdict(float)
        self.last_scan = defaultdict(float)
        self.last_poll, self.heartbeat = 0.0, time.time()
        self.stopping = asyncio.Event()
        self.boot = time.time()
        self.fatal = None
        self.next_health = 0
        self.connection_checked = {}
        from voice_runtime import VoiceRuntime
        self.voice = VoiceRuntime(self)
        from search_runtime import SearchRuntime
        self.search = SearchRuntime(self)
        from journal_broadcast import BroadcastManager
        self.broadcast = BroadcastManager(self)
        from journal_storage import MediaBudget
        self.media_budget = MediaBudget(self.path.parent,self.bot_id)
        logging.getLogger('httpx').setLevel(logging.WARNING)
        logging.getLogger('httpcore').setLevel(logging.WARNING)

    async def work(self, owner, operation, *args, export=False):
        loop = asyncio.get_running_loop()
        pool = self.export_pools[owner % len(self.export_pools)] if export else self.primary_pool if owner == self.primary_owner else self.pool
        return await loop.run_in_executor(pool, functools.partial(self.profiles.invoke, owner, operation, *args))

    def ingest(self, updates, observed=None):
        observed = time.time() if observed is None else observed
        count, size = self.db.execute('SELECT count(*),COALESCE(sum(length(data)),0) FROM jr_inbox').fetchone()
        if shutil.disk_usage(self.path.parent).free < 64*1024**2:
            self.metrics.count("low_disk")
            return False
        packets = [(update, self.central.pack(minimize(update))) for update in updates]
        if count + len(packets) > self.config.inbox_count or size + sum(len(blob) for _, blob in packets) > self.config.inbox_bytes:
            self.metrics.count('backpressure')
            return False
        cursor = self.central.get('cursor')
        with self.db:
            for update, blob in packets:
                ident = update['update_id']
                if cursor and observed - cursor[1] < 6 * 86400 and ident < cursor[0]:
                    continue
                owner = Accounts.private_sender(update.get('message') or {})
                if owner:
                    self.db.execute('INSERT OR IGNORE INTO journal_accounts VALUES (?,0)', (owner,))
                owner = owner or Accounts.callback_sender(update.get('callback_query') or {},self.bot_id)
                event = update.get('business_connection') or next((update[n] for n in self.bot.UPDATES[2:] if n in update), {})
                lane = self.central.index(('ingress_lane', owner if owner else event.get('business_connection_id', event.get('id'))))
                scope = self.central.index(('ingress_scope', event.get('business_connection_id'), (event.get('chat') or {}).get('id')))
                control = (event.get('text') or '').startswith(('/archive_consent ', '/archive_revoke', '/probe_consent '))
                self.db.execute('INSERT OR IGNORE INTO jr_inbox(id,data,received,expires,owner,lane,scope,control) VALUES (?,?,?,?,?,?,?,?)',
                                (ident, blob, observed, observed+self.config.inbox_ttl, owner, lane, scope, int(control)))
                self.central.put([ident+1, observed], 'cursor')
                self.metrics.count('accepted')
        return True

    async def poll(self):
        errors = 0
        while not self.stopping.is_set():
            count, size = self.db.execute('SELECT count(*),COALESCE(sum(length(data)),0) FROM jr_inbox').fetchone()
            if count >= self.config.inbox_count or size >= self.config.inbox_bytes:
                await asyncio.sleep(.1)
                continue
            cursor = self.central.get('cursor')
            try:
                updates = await self.api.call('getUpdates', offset=cursor[0] if cursor and time.time()-cursor[1] < 6*86400 else 0,
                                              timeout=self.config.poll_timeout, limit=min(100, self.config.inbox_count-count), allowed_updates=[*self.bot.UPDATES,'callback_query'])
                self.last_poll = time.time()
                if not self.ingest(updates):
                    await asyncio.sleep(.1)
                errors = 0
            except self.bot.ApiError as error:
                self.error(error)
                if error.code in (401, 409):
                    self.fatal = error
                    self.stopping.set()
                    return
                errors += 1
                await asyncio.sleep(min(30, max(error.retry, 2**min(errors, 5))) + random.random())
            except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
                self.metrics.count('ingress_errors')
                await asyncio.sleep(1)

    def error(self, error):
        self.metrics.count('errors')
        if error.code == 429:
            self.metrics.count('api_429')
        elif error.code >= 500:
            self.metrics.count('api_5xx')
        if error.category == 'timeout':
            self.metrics.count('timeouts')
        if error.code == 401:
            self.fatal = error
            self.stopping.set()

    async def route(self, update):
        if 'callback_query' in update:
            owner=Accounts.callback_sender(update['callback_query'],self.bot_id)
            if owner and self.db.execute('SELECT 1 FROM journal_accounts WHERE user_id=?',(owner,)).fetchone():
                return owner,None
            return None,None
        if 'message' in update:
            return Accounts.private_sender(update['message']), None
        connection = update.get('business_connection')
        event = connection or next((update[name] for name in self.bot.UPDATES[2:] if name in update), None)
        if not event:
            return None, None
        cid = event['id'] if connection else event['business_connection_id']
        key = self.central.index(('business_route', cid))
        row = self.db.execute('SELECT user_id FROM journal_connections WHERE connection=?', (key,)).fetchone()
        if row and connection is None:
            return row[0], None
        if connection is None:
            connection = await self.api.call('getBusinessConnection', business_connection_id=cid)
        if not valid_connection(connection, cid):
            return None, None
        owner = connection['user']['id']
        if connection['id'] != cid or row and row[0] != owner or not self.db.execute('SELECT 1 FROM journal_accounts WHERE user_id=?', (owner,)).fetchone():
            return None, None
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO journal_connections VALUES (?,?)', (key, owner))
        return owner, connection

    def spawn(self, coroutine, collection=None, key=None):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        def done(finished):
            self.tasks.discard(finished)
            if collection is not None:
                collection.discard(key)
            if not finished.cancelled() and finished.exception():
                self.metrics.count('task_errors')
                print('runtime: task_failed', flush=True)
        task.add_done_callback(done)
        return task

    async def process_row(self, row):
        ident, blob, received, expires, _owner, _due, attempts = row
        started = time.monotonic()
        self.metrics.sample("queue_wait_seconds", max(0, time.time()-received))
        try:
            update = self.central.unpack(blob)
            owner, connection = await self.route(update)
            if owner is not None:
                async with self.owner_locks[owner]:
                    if self.central.get('broadcast_update', ident):
                        revoked = None
                    else:
                        if Accounts.private_sender(update.get('message') or {}) == owner:
                            from broadcast_audience import observe_private
                            await self.work(owner,observe_private,owner,received)
                        if await self.broadcast.handle(update):
                            with self.db:self.central.put(True,'broadcast_update',ident,expires_at=int(time.time())+2*86400)
                            revoked = None
                        else:
                            revoked = await self.work(owner, self.apply, update, received, connection)
                if self.command_menu and 'message' in update:self.command_menu.ensure(owner,((update.get('message') or {}).get('from') or {}).get('language_code'))
                self.existing_owners.add(owner)
                self.idle_until[owner] = 0
                self.maintenance_after[owner] = 0
                if revoked:
                    chat, cid = revoked
                    with self.db:
                        self.db.execute('DELETE FROM jr_inbox WHERE scope=? AND control=0',
                                        (self.central.index(('ingress_scope', cid, chat)),))
            with self.db:
                self.db.execute('DELETE FROM jr_inbox WHERE id=?', (ident,))
            self.metrics.count('processed')
            self.metrics.sample('ingress_wait_seconds', max(0, time.time()-received))
        except self.bot.ApiError as error:
            self.error(error)
            if error.code in (400, 403, 404):
                with self.db:
                    self.db.execute('DELETE FROM jr_inbox WHERE id=?', (ident,))
                self.metrics.count('route_rejected')
            else:
                with self.db:
                    self.db.execute('UPDATE jr_inbox SET attempts=attempts+1,due=? WHERE id=?',
                                    (time.time()+min(60, max(error.retry, 2**min(attempts+1, 5)))+random.random(), ident))
        except Exception:
            self.metrics.count('handler_errors')
            with self.db:
                self.db.execute('UPDATE jr_inbox SET attempts=attempts+1,due=? WHERE id=?', (time.time()+30, ident))
            print('runtime: account_event_deferred', flush=True)
        finally:
            self.metrics.sample('processing_seconds', time.monotonic()-started)

    def apply(self, account, update, received, connection):
        store = account.store
        ident, owner = update['update_id'], store.get('owner')
        revoked = None
        text = (update.get('message') or update.get('business_message') or {}).get('text', '').strip()
        if text.startswith(('/archive_off ', '/archive_delete ')) or text == '/archive_revoke':
            try:
                chat = int(text.split()[1]) if text != '/archive_revoke' else update['business_message']['chat']['id']
                revoked = (chat, store.archive.policy(owner, chat).get('cid'))
            except (ValueError, KeyError, IndexError):
                pass
        with store.db:
            if store.get('account_update', ident):
                return
            boundary = store.archive.queue_boundary()
            if connection is not None and 'business_connection' not in update:
                store.archive.access.remember(connection, received)
            if (update.get('message') or {}).get('text', '').strip() == '/runtime_status':
                # Ordinary users only receive per-profile queue counts, never another account.
                queued = store.db.execute('SELECT count(*) FROM queue').fetchone()[0]
                store.say(owner, f'Journal {self.bot.VERSION}. Ваша очередь: {queued}.')
            else:
                account.store.memory.last_reason=None
                if (update.get('message') or {}).get('text', '').split()[:1] in (['/archive_export'], ['/archive_export_csv']):
                    store.say(owner, 'Запрос принят. Формирую архив.')
                self.bot.handle(store, update, None, lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError('Unresolved connection')),
                                account.diagnostics, received)
            reason=getattr(account.store.memory,"last_reason",None)
            if reason:self.metrics.count("memory_reason_"+reason)
            # The acknowledgement has its own short job; materialization is deferred.
            text = (update.get('message') or {}).get('text', '')
            priority = -10 if 'callback_query' in update else 0 if 'message' in update else 10
            store.db.execute('INSERT OR IGNORE INTO jr_priority SELECT id,?,? FROM queue WHERE id>?',
                             (priority, time.time(), boundary))
            store.put(True, 'account_update', ident, expires_at=int(time.time()) + 2 * 86400)
        if account.diagnostics:
            account.diagnostics.observe(store, update, received)
        return revoked

    def prepare(self, account):
        store = account.store
        now = time.time()
        stats = store.db.execute('SELECT count(*),MIN(p.created) FROM queue q LEFT JOIN jr_priority p ON p.id=q.id').fetchone()
        with self.metrics.lock:
            self.metrics.queues[store.get('owner')] = (stats[0], stats[1] or now)
        if store.get('ja_send_cooldown'):
            return None
        row = store.db.execute('''SELECT q.id,q.job,COALESCE(d.attempts,0),COALESCE(p.created,?)
            FROM queue q LEFT JOIN ja_delivery d ON d.id=q.id LEFT JOIN jr_priority p ON p.id=q.id
            WHERE (d.due IS NULL OR d.due<=?) AND NOT EXISTS (
              SELECT 1 FROM ja_queue current JOIN ja_queue earlier ON current.scope=earlier.scope AND earlier.id<q.id
              JOIN queue old ON old.id=earlier.id WHERE current.id=q.id)
            ORDER BY COALESCE(p.priority,10),q.id LIMIT 1''', (now, now)).fetchone()
        if not row:
            return None
        job, blob, attempts, created = row
        method, payload = store.unpack(blob)
        control = method=='answerCallbackQuery' and payload.get('_journal_owner')==store.get('owner')
        if not control and payload.get('chat_id') != store.get('owner'):
            with store.db:
                store.db.execute('DELETE FROM queue WHERE id=?', (job,))
            return None
        tagged = store.db.execute('SELECT version,export_page FROM ja_queue WHERE id=?', (job,)).fetchone()
        heavy = bool(tagged and (tagged[0] or tagged[1])) or '_archive_csv' in payload
        return job, blob, attempts, created, method, payload, heavy

    def build(self, account, item):
        job, blob, attempts, created, method, payload, _heavy = item
        started = time.monotonic()
        store = account.store
        if method=='answerCallbackQuery':return method,{k:v for k,v in payload.items() if k!='_journal_owner'},None
        if '_journal_ui' in payload:
            if not self.ui_valid(store,payload):return None
            payload={k:v for k,v in payload.items() if k!='_journal_ui'}
        if '_probe_result' in payload:
            upload = store.probe.upload(payload['_probe_result']) if store.probe else None
            return ('sendDocument', {'chat_id': payload['chat_id']}, upload) if upload else None
        override, upload = store.archive.outgoing(job, payload)
        self.metrics.sample('outgoing_build_seconds', time.monotonic()-started)
        if override == 'expired':
            return None
        if override == 'sendDocument':
            return override, {'chat_id': payload['chat_id']}, upload
        return method, payload, upload

    @staticmethod
    def ui_valid(store,payload):
        info=payload.get('_journal_ui')
        return not info or (payload.get('chat_id')==store.get('owner') and info['expires']>time.time()
                            and all(due>time.time() and store.archive.access.allowed(store.get('owner'),chat)
                                    for chat,due in info['sources'])
                            and all(getattr(store.search,'deep',False)
                                    and (source:=store.search.index.read_source(version)) is not None
                                    and source['digest']==digest for version,digest in info.get('references',[])))

    def valid(self, account, item, deadline=True):
        job, blob = item[:2]
        row = account.store.db.execute('SELECT job FROM queue WHERE id=?', (job,)).fetchone()
        if not row or row[0] != blob:
            return False
        if deadline and not self.ui_valid(account.store,account.store.unpack(blob)[1]):return False
        row = account.store.db.execute('SELECT deadline,scope FROM ja_queue WHERE id=?', (job,)).fetchone()
        return (not deadline or not row or row[0] > time.time()
                and account.store.archive.access.allowed_scope(row[1]))

    def finish_send(self, account, item, error):
        store, job = account.store, item[0]
        if not self.valid(account, item, deadline=False):
            return
        with store.db:
            if error is not None and error.code == 401:
                return
            if error is not None and (error.code == 429 or error.code >= 500 and item[2] < 4):
                delay = max(error.retry, 1 if error.code == 429 else 2**(item[2]+1)) + random.random()
                store.db.execute('REPLACE INTO ja_delivery VALUES (?,?,?)', (job, item[2]+(error.code != 429), int(time.time()+delay)+1))
                self.metrics.count('retries')
            else:
                if error:
                    self.metrics.count('terminal_failures')
                store.db.execute('DELETE FROM queue WHERE id=?', (job,))

    async def refresh_access(self, owner, cid, *, force=False):
        """Refresh connection facts without holding a profile lock over HTTP.

        This can detect connection disablement, not a per-dialog exclusion:
        HTTP Bot API has no recipients query. A newer update wins over this GET.
        """
        if not cid:
            return False
        def state(account):
            return (account.store.get('conn', cid), account.store.get('jn_connection', cid))
        async with self.owner_locks[owner]:
            before = await self.work(owner, state)
        if before[0] is not True:
            return False
        key = (owner, cid)
        if not force and time.monotonic() - self.connection_checked.get(key, -60) < 30:
            return True
        try:
            connection = await self.api.call('getBusinessConnection', business_connection_id=cid)
        except self.bot.ApiError as error:
            self.error(error)
            if error.code not in (400, 403, 404):
                raise
            connection = None
        accepted = valid_connection(connection, cid, owner)
        def update(account):
            store = account.store
            if state(account) != before:
                return store.get('conn', cid) is True
            with store.db:
                if accepted:
                    store.archive.access.remember(connection, time.time())
                else:
                    store.put(False, 'conn', cid)
                    store.archive.access.cancel_connection(cid)
            return accepted and connection['is_enabled']
        async with self.owner_locks[owner]:
            result = await self.work(owner, update)
        self.connection_checked[key] = time.monotonic()
        return result

    def outgoing_connection(self, account, item):
        row = account.store.db.execute('SELECT scope FROM ja_queue WHERE id=?', (item[0],)).fetchone()
        if row:
            context = account.store.archive.access.scope_context(row[0])
            return context.get('cid') if context else None
        return None

    async def deliver(self, owner):
        try:
            async with self.owner_locks[owner]:
                item = await self.work(owner, self.prepare)
            if not item:
                self.idle_until[owner] = time.time()+.5
                return
            cid = await self.work(owner, self.outgoing_connection, item)
            if cid and not await self.refresh_access(owner, cid, force=item[-1]):
                return
            if item[-1]:
                built = await self.work(owner, self.build, item, export=True)
            else:
                async with self.owner_locks[owner]:
                    built = await self.work(owner, self.build, item)
            if built and cid and item[-1] and not await self.refresh_access(owner, cid, force=True):
                return
            if built and await self.work(owner, self.valid, item):
                method, params, upload = built
                error = None
                try:
                    self.metrics.sample('send_wait_seconds', max(0, time.time()-item[3]))
                    self.send_after[owner] = time.time()+1
                    try:
                        await self.api.call(method, _upload=upload, **params)
                    except self.bot.ApiError as initial:
                        if initial.code != 400 or not await self.work(owner, self.valid, item):
                            raise
                        if method in ('editMessageText','editMessageCaption','editMessageReplyMarkup'):
                            pass  # Missing or already-identical card; no duplicate/new error message.
                        elif upload and method != 'sendDocument':
                            await self.api.call(method, **params)
                        elif method not in ('sendMessage','answerCallbackQuery'):
                            await self.api.call('sendMessage', chat_id=owner,
                                                text='Telegram не смог отправить вложение или экспорт.')
                        else:
                            raise
                except self.bot.ApiError as exc:
                    error = exc
                    self.error(exc)
                    if exc.code == 429:
                        # Telegram supplies no reliable global-vs-chat scope in retry_after.
                        # Apply to the affected recipient; global send semaphore remains bounded.
                        self.send_after[owner] = time.time()+max(1, exc.retry)
                async with self.owner_locks[owner]:
                    await self.work(owner, self.finish_send, item, error)
                self.metrics.sample('delivery_seconds', max(0, time.time()-item[3]))
            else:
                async with self.owner_locks[owner]:
                    await self.work(owner, self.finish_send, item, None)
        except Exception:
            self.metrics.count('delivery_errors')
            self.send_after[owner] = time.time()+5
            print('runtime: account_delivery_deferred', flush=True)

    def media_candidate(self, account):
        archive = account.store.archive
        now = time.time()
        row = account.store.db.execute('''SELECT v.id,v.data FROM ja_versions v JOIN ja_messages m ON m.id=v.msg
            WHERE availability='pending' AND due<=? AND retain_until>? ORDER BY due,v.id LIMIT 1''', (now, now)).fetchone()
        if not row:
            return None
        version, blob = row
        data = account.store.unpack(blob)
        if not archive.access.allowed(account.store.get('owner'), data['chat_id']):
            return None
        used = account.store.db.execute('SELECT COALESCE(sum(length(media)),0) FROM ja_versions').fetchone()[0]
        free = shutil.disk_usage(self.path.parent).free
        budget = min(MAX_FILE, max(0, (min(MAX_MEDIA-used, free-64*1024**2)-1024)*3//4))
        if budget <= 0:
            with account.store.db:
                account.store.db.execute("UPDATE ja_versions SET availability='quota' WHERE id=?", (version,))
            return None
        return version, data['file_id'], budget

    async def download(self, owner):
        async with self.owner_locks[owner]:
            candidate = await self.work(owner, self.media_candidate)
        if not candidate:
            return
        version, file_id, budget = candidate
        budget,charge = self.media_budget.claim(budget)
        if not budget:
            self.metrics.count('media_global_budget');return
        try:
            await self.download_claimed(owner,version,file_id,budget)
        finally:
            self.media_budget.release(charge)

    async def download_claimed(self,owner,version,file_id,budget):
        def context(account):
            data = account.store.archive.version(version)
            return data and data['business_connection_id']
        cid = await self.work(owner, context)
        if not cid or not await self.refresh_access(owner, cid):
            return
        result = error = None
        try:
            result = await self.api.fetch(file_id, budget)
        except Exception as exc:
            error = exc
        def complete(account):
            class Result:
                def result(self):
                    if error:
                        raise error
                    return result
            account.store.archive.finish_fetch(version, Result(), int(time.time()))
        async with self.owner_locks[owner]:
            await self.work(owner, complete)

    def maintenance(self, account):
        now = int(time.time())
        owner = account.store.get("owner")
        if now >= self.cleanup_after[owner]:
            account.store.purge_expired()
            account.store.archive.cleanup(now)
            self.cleanup_after[owner] = now+3600
        with account.store.db:
            account.store.voice.cleanup(now)
        wait = account.store.memory.step(now)
        if account.store.probe:
            account.store.probe.step()
            wait = min(wait, 1)
        return max(1, min(wait, 25))

    def health(self):
        count, oldest = self.db.execute('SELECT count(*),MIN(received) FROM jr_inbox').fetchone()
        now = time.time()
        report = self.metrics.snapshot()
        report.update(format=1, version=self.bot.VERSION, at=now, heartbeat=self.heartbeat,
                      last_poll=self.last_poll, inbox=count, oldest_age=now-oldest if oldest else 0,
                      handlers=len(self.handling), deliveries=len(self.sending), downloads=len(self.downloading),
                      tasks=len(self.tasks), sqlite_profile_connections=sum(len(cache) for cache in self.profiles.all_caches),
                      worker_threads=sum(t.name.startswith(('journal-account','journal-primary','journal-export','probe')) for t in threading.enumerate()), peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
                      cpu_seconds=time.process_time(), free_disk=shutil.disk_usage(self.path.parent).free,
                      healthy=now-self.heartbeat < 10 and (not count or now-oldest < 120) and not self.metrics.counts['expired_ingress'],
                      external_api_stale=now-(self.last_poll or self.boot) > 90)
        report['voice']=self.voice.snapshot()
        report['search']=self.search.snapshot()
        target = self.path.parent / '.journal-health.json'
        temporary = target.with_suffix('.tmp')
        temporary.write_text(json.dumps(report))
        temporary.chmod(0o600)
        temporary.replace(target)
        return report

    async def schedule(self):
        while not self.stopping.is_set():
            self.heartbeat = time.time()
            # Expiry is an explicit privacy limit, reported as a fault, never silent success.
            with self.db:
                expired = self.db.execute('DELETE FROM jr_inbox WHERE expires<=?', (time.time(),)).rowcount
            if expired:
                self.metrics.count('expired_ingress', expired)
                print('runtime: ingress_retention_exceeded', flush=True)
            rows = self.db.execute('''SELECT q.id,q.data,q.received,q.expires,q.owner,q.due,q.attempts FROM jr_inbox q
                WHERE q.due<=? AND NOT EXISTS(SELECT 1 FROM jr_inbox old WHERE old.lane=q.lane AND old.id<q.id)
                ORDER BY q.id''', (time.time(),)).fetchall()
            for row in rows:
                if row[0] in self.handling or len(self.handling) >= self.config.workers:
                    continue
                self.handling.add(row[0])
                self.spawn(self.process_row(row), self.handling, row[0])
            owners = [r[0] for r in self.db.execute('SELECT user_id FROM journal_accounts ORDER BY next_tick,user_id')]
            self.voice.schedule_many(owners)
            if not self.handling:self.search.schedule_many(owners)
            if not self.handling:self.broadcast.schedule_tick()
            for owner in owners:
                if owner not in self.sending and len(self.sending) < self.config.senders and max(self.send_after[owner], self.idle_until[owner]) <= time.time():
                    self.sending.add(owner)
                    self.last_scan[owner] = time.time()
                    self.spawn(self.deliver(owner), self.sending, owner)
                    with self.db:
                        self.db.execute('UPDATE journal_accounts SET next_tick=? WHERE user_id=?', (int(time.time()*1000), owner))
                if owner not in self.downloading and len(self.downloading) < self.config.media and self.last_scan[('media', owner)] < time.time()-1:
                    self.downloading.add(owner)
                    self.last_scan[('media', owner)] = time.time()
                    self.spawn(self.download(owner), self.downloading, owner)
                if self.maintenance_after[owner] <= time.time():
                    self.maintenance_after[owner] = time.time()+1
                    async def maintain(o=owner):
                        async with self.owner_locks[o]:
                            delay = await self.work(o, self.maintenance)
                        self.maintenance_after[o] = time.time()+delay
                    # Maintenance shares handler budget, never creates N pending executor jobs.
                    if len(self.tasks) < self.config.workers+self.config.senders+self.config.media+2:
                        self.spawn(maintain())
            if time.time() >= self.next_health:
                self.health()
                self.next_health = time.time()+5
            await asyncio.sleep(.02)

    async def run(self):
        poller = asyncio.create_task(self.poll())
        scheduler = asyncio.create_task(self.schedule())
        try:
            stopped = asyncio.create_task(self.stopping.wait())
            done, _ = await asyncio.wait((poller, scheduler, stopped), return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                if task is not stopped and not task.cancelled() and task.exception():
                    self.fatal = self.bot.ApiError(500, category='internal_runtime')
                    self.stopping.set()
            stopped.cancel()
            await asyncio.gather(stopped, return_exceptions=True)
        finally:
            poller.cancel()
            scheduler.cancel()
            await asyncio.gather(poller, scheduler, return_exceptions=True)
            # Finish outstanding DB operations instead of closing connections in another thread.
            if self.tasks:
                await asyncio.gather(*list(self.tasks), return_exceptions=True)
            await self.broadcast.close()
            for pool, count in ((self.pool, self.config.workers), (self.primary_pool, 1), *((p, 1) for p in self.export_pools)):
                barrier = threading.Barrier(count)
                def close_worker():
                    self.profiles.close_local()
                    barrier.wait(timeout=15)
                futures = [pool.submit(close_worker) for _ in range(count)]
                await asyncio.gather(*(asyncio.wrap_future(f) for f in futures))
                pool.shutdown(wait=True, cancel_futures=True)
            await self.voice.close()
            await self.search.close()
            self.db.close()
            await self.api.close()
        if self.fatal:
            raise self.fatal


async def serve(bot, token, me, path, key):
    from journal_transport import AsyncTelegram
    config, metrics = Config.environment(), Metrics()
    api = AsyncTelegram(token, bot.ApiError, metrics, config.senders, config.media)
    # Probe is the pre-existing isolated experiment, never enabled automatically.
    probe_fetch = lambda file_id, limit: bot.fetch_file(bot.telegram(token), token, file_id, limit)
    runtime = Runtime(bot, path, key, me['id'], api, config, probe_fetch)
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, runtime.stopping.set)
    print(f'Журнал {bot.VERSION}. Бот запущен.', flush=True)
    from journal_commands import CommandMenu
    runtime.command_menu=CommandMenu(api,bot.ApiError)
    menu_task=asyncio.create_task(runtime.command_menu.reconcile())
    try:await runtime.run()
    finally:
        menu_task.cancel()
        await asyncio.gather(menu_task,return_exceptions=True)
        await runtime.command_menu.close()
