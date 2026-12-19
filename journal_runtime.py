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
import inspect
import secrets
from runtime_safety import ProfileLock,WorkTimeout,LockContractError,lock_snapshot,operation_category,admin_event,ingress_deadline,SearchQueryDeferred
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
from journal_icons import IconDispatch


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
    handler_timeout: int = 30
    work_timeout: int = 15
    shutdown_timeout: int = 20

    @classmethod
    def environment(cls):
        obj = cls()
        for name in obj.__dataclass_fields__:
            value = int(os.environ.get('JOURNAL_' + name.upper(), getattr(obj, name)))
            if not 1 <= value <= (128 * 1024 * 1024 if name == 'inbox_bytes' else 100000 if name == 'inbox_count' else 86400 if name == 'inbox_ttl' else 32 if name in ('workers', 'senders', 'exporters', 'media') else 120 if name in ('handler_timeout','work_timeout','shutdown_timeout') else 25):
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


def minimize(value, _depth=0):
    """Never spool protected bytes, captions or nested protected file identifiers."""
    if _depth > 12:
        return None
    if isinstance(value, list):
        return [minimize(item, _depth + 1) for item in value]
    if not isinstance(value, dict):
        return value
    chat = value.get('chat') if isinstance(value.get('chat'), dict) else {}
    if is_ephemeral(value) or value.get('has_protected_content') or chat.get('has_protected_content') or 'paid_media' in value:
        safe = {k: minimize(v, _depth + 1) for k, v in value.items() if k in (
            'message_id', 'business_connection_id', 'chat', 'from', 'date', 'edit_date',
            'ttl_seconds', 'has_protected_content', 'is_ephemeral', 'ephemeral_message_id')}
        safe.update({k: [] if k == 'photo' else {} for k in value if k in ('photo','video','video_note','voice','audio','document','animation','sticker')})
        return safe
    return {k: minimize(v, _depth + 1) for k, v in value.items() if k not in ('thumbnail', 'thumb')}


def _is_signed_int(value):
    return type(value) is int and -(2**63) <= value < 2**63


def valid_update(update):
    """Validate Telegram update types before encryption and durable queueing.

    Telegram is an authenticated upstream, but malformed or schema-changed
    updates must be dropped locally instead of crashing the poll loop or a
    profile handler. Unknown update types remain harmless and are rejected by
    routing.
    """
    if not isinstance(update, dict) or not _is_signed_int(update.get('update_id')):
        return False
    event_keys = [name for name in (
        'message', 'callback_query', 'business_connection', 'business_message',
        'edited_business_message', 'deleted_business_messages') if name in update]
    if len(event_keys) > 1:
        # Telegram delivers one update kind per envelope; ambiguous mixed
        # envelopes are rejected before encryption/routing.
        return False
    if 'message' in update:
        message = update['message']
        if not isinstance(message, dict):
            return False
        chat = message.get('chat')
        if not isinstance(chat, dict):
            return False
        if 'id' in chat and not _is_signed_int(chat['id']):
            return False
        if 'type' in chat and not isinstance(chat['type'], str):
            return False
        if 'from' in message and not isinstance(message['from'], dict):
            return False
        if 'text' in message and not isinstance(message['text'], str):
            return False
        if 'caption' in message and not isinstance(message['caption'], str):
            return False
        if 'date' in message and not _is_signed_int(message['date']):
            return False
        if 'message_id' in message and not _is_signed_int(message['message_id']):
            return False
    if 'callback_query' in update:
        query = update['callback_query']
        if not isinstance(query, dict):
            return False
        if 'id' in query and not isinstance(query['id'], str):
            return False
        if 'from' in query and not isinstance(query['from'], dict):
            return False
        if 'data' in query and query['data'] is not None and not isinstance(query['data'], str):
            return False
        message = query.get('message')
        if message is not None:
            if not isinstance(message, dict):
                return False
            chat = message.get('chat')
            if not isinstance(chat, dict):
                return False
            if 'id' in chat and not _is_signed_int(chat['id']):
                return False
            if 'type' in chat and not isinstance(chat['type'], str):
                return False
            if 'from' in message and not isinstance(message['from'], dict):
                return False
            if 'message_id' in message and not _is_signed_int(message['message_id']):
                return False
    if 'business_connection' in update:
        connection = update['business_connection']
        if not isinstance(connection, dict):
            return False
        if not isinstance(connection.get('id'), str):
            return False
        user = connection.get('user')
        if not isinstance(user, dict) or not _is_signed_int(user.get('id')):
            return False
        if 'is_enabled' in connection and type(connection['is_enabled']) is not bool:
            return False
    for name in ('business_message', 'edited_business_message', 'deleted_business_messages'):
        if name not in update:
            continue
        message = update[name]
        if not isinstance(message, dict):
            return False
        chat = message.get('chat')
        if not isinstance(chat, dict) or not _is_signed_int(chat.get('id')):
            return False
        if 'type' in chat and not isinstance(chat['type'], str):
            return False
        cid = message.get('business_connection_id')
        if not isinstance(cid, str) or not cid:
            return False
        if 'from' in message and not isinstance(message['from'], dict):
            return False
        if 'date' in message and not _is_signed_int(message['date']):
            return False
        if name == 'deleted_business_messages':
            ids = message.get('message_ids')
            if ids is not None and (not isinstance(ids, list) or any(type(v) is not int for v in ids)):
                return False
        else:
            if 'message_id' in message and not _is_signed_int(message['message_id']):
                return False
            if 'text' in message and not isinstance(message['text'], str):
                return False
            if 'caption' in message and not isinstance(message['caption'], str):
                return False
            if 'edit_date' in message and not _is_signed_int(message['edit_date']):
                return False
    return True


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
            from intelligence_context import SourceJobs
            store.intelligence=SourceJobs(store,getattr(getattr(r,'intelligence',None),'mode','BASELINE'))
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
            legacy_outbox=not store.db.execute("SELECT 1 FROM sqlite_master WHERE name='jr_sends'").fetchone()
            store.db.executescript("""
                CREATE TABLE IF NOT EXISTS jr_sends(id INTEGER PRIMARY KEY,state TEXT NOT NULL,run TEXT NOT NULL,updated REAL NOT NULL);
                CREATE TRIGGER IF NOT EXISTS jr_send_remove AFTER DELETE ON queue BEGIN DELETE FROM jr_sends WHERE id=OLD.id;END;
            """)
            with store.db:
                if legacy_outbox:
                    # В 2.4.8 нет send ledger: оставшийся job мог уже уйти в API.
                    # Отсутствие ledger не является доказательством отсутствия эффекта.
                    store.db.execute("INSERT OR IGNORE INTO jr_sends SELECT id,'UNKNOWN','legacy-unproven',? FROM queue",(time.time(),))
                store.db.execute("UPDATE jr_sends SET state='UNKNOWN' WHERE state='SENDING' AND run<>?",(r.boot_id,))
            cache[owner] = account
        cache.move_to_end(owner)
        return cache[owner]

    def invoke(self, owner, operation, *args, deadline=None):
        if deadline is not None and time.time()>=deadline:raise WorkTimeout('INGRESS_RETENTION_EXCEEDED')
        account=self.get(owner)
        story = getattr(self.runtime, "story", None)
        account.store.stories = story.vault if story else None
        account.store.voice.provider_state=self.runtime.voice.ready()
        if getattr(self.local,'in_operation',False):raise LockContractError('NESTED_PROFILE_WORK')
        self.local.in_operation=True;self.local.deadline=deadline
        try:
            result=operation(account,*args)
            if inspect.isawaitable(result):
                result.close();raise LockContractError('ASYNC_PROFILE_OPERATION')
            return result
        finally:self.local.in_operation=False;self.local.deadline=None

    def close_local(self):
        cache = getattr(self.local, 'cache', {})
        for account in cache.values():
            account.close()
        cache.clear()


class Runtime:
    def __init__(self, bot, path, key, bot_id, transport, config=None, probe_fetch=None):
        self.bot, self.path, self.key, self.bot_id = bot, Path(path), key, bot_id
        self.api, self.config = transport, config or Config()
        self.icons = IconDispatch.configured()
        self.metrics = transport.metrics
        self.probe_fetch = probe_fetch
        self.command_menu = None
        self.db = sqlite3.connect(self.path, timeout=5)
        self.central = bot.Store(self.db, key)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA busy_timeout=5000')
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS jr_profile_bootstrap(owner INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS journal_accounts(user_id INTEGER PRIMARY KEY,next_tick INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS journal_connections(connection BLOB PRIMARY KEY,user_id INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS jr_route_recheck(connection BLOB PRIMARY KEY);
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
        self.existing_owners -= {row[0] for row in self.db.execute('SELECT owner FROM jr_profile_bootstrap')}
        # Legacy: первоначальная регистрация была атомарна с ещё не обработанным ingress.
        self.existing_owners -= {row[0] for row in self.db.execute("SELECT DISTINCT owner FROM jr_inbox q JOIN jr_ingress x USING(id) WHERE owner IS NOT NULL AND x.state='PENDING'")} if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='jr_ingress'").fetchone() else set()
        self.profiles = WorkerProfiles(self)
        self.pool = ThreadPoolExecutor(max_workers=self.config.workers, thread_name_prefix='journal-account')
        self.primary_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='journal-primary')
        self.export_pools = [ThreadPoolExecutor(max_workers=1, thread_name_prefix='journal-export') for _ in range(self.config.exporters)]
        self.tasks = set()
        self.ingress_waiters = set()
        self.handling, self.sending, self.downloading = set(), set(), set()
        self.owner_locks = defaultdict(lambda:ProfileLock(self.metrics))
        self.work_gates=defaultdict(lambda:asyncio.Semaphore(1))
        self.pending_work={};self.work_sequence=0;self.boot_id=secrets.token_hex(12)
        self.handler_info={};self.handling_owners=set();self.maintaining=set();self.admitted={}
        self.outbox_states={}
        self.last_ingress_progress=time.time();self.last_outbox_progress=time.time()
        self.shutdown_status='RUNNING';self.requires_hard_exit=False
        self.recovering=bool(self.db.execute('SELECT 1 FROM jr_inbox').fetchone())
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS jr_ingress(id INTEGER PRIMARY KEY,state TEXT NOT NULL,started REAL NOT NULL DEFAULT 0,
            reason TEXT,expires REAL NOT NULL);
          CREATE TABLE IF NOT EXISTS jr_admin_effects(id INTEGER PRIMARY KEY,campaign TEXT NOT NULL,expires REAL NOT NULL);
        """)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO jr_ingress SELECT id,'PENDING',0,NULL,expires FROM jr_inbox")
            # Ingress делает только сетевые GET; отправка идёт через durable outbox.
            # После смерти прежнего процесса его потоки больше не способны писать.
            pass  # V3 reconciliation проверяет эффекты вместо unconditional reset.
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
        self.next_voice_notice = 0.0
        self.connection_checked = {}
        from ingress_recovery import Recovery
        self.recovery=Recovery(self);self.next_reconcile=0;self.canary_task=None;self.reconcile_task=None
        from control_plane import ControlPlane
        self.control=ControlPlane(self)
        from voice_runtime import VoiceRuntime
        self.voice = VoiceRuntime(self)
        from intelligence_runtime import IntelligenceRuntime
        self.intelligence=IntelligenceRuntime(self)
        from search_runtime import SearchRuntime
        self.search = SearchRuntime(self)
        from journal_broadcast import BroadcastManager
        self.broadcast = BroadcastManager(self)
        from journal_storage import MediaBudget
        self.media_budget = MediaBudget(self.path.parent,self.bot_id)
        from story_service import configure
        self.story = configure(self)
        logging.getLogger('httpx').setLevel(logging.WARNING)
        logging.getLogger('httpcore').setLevel(logging.WARNING)

    async def work(self, owner, operation, *args, export=False):
        if getattr(self.profiles.local,'in_operation',False):raise LockContractError('NESTED_PROFILE_WORK')
        loop=asyncio.get_running_loop();gate=self.work_gates[(owner,'export' if export else 'profile')]
        try:
            async with asyncio.timeout(self.config.work_timeout):await gate.acquire()
        except TimeoutError:raise WorkTimeout('EXECUTOR_SATURATED') from None
        pool=self.export_pools[owner % len(self.export_pools)] if export else self.primary_pool if owner==self.primary_owner else self.pool
        self.work_sequence+=1;token=self.work_sequence
        try:future=pool.submit(self.profiles.invoke,owner,operation,*args,deadline=ingress_deadline.get())
        except BaseException:gate.release();raise
        self.pending_work[token]={'owner':owner,'since':time.monotonic(),'pool':pool,'future':future,'export':export}
        def completed(_):
            def release():self.pending_work.pop(token,None);gate.release()
            try:loop.call_soon_threadsafe(release)
            except RuntimeError:pass
        future.add_done_callback(completed)
        wrapped=asyncio.wrap_future(future)
        wrapped.add_done_callback(lambda f:f.exception() if not f.cancelled() else None)
        try:
            async with asyncio.timeout(self.config.work_timeout):result=await asyncio.shield(wrapped)
            with self.db:self.db.execute('DELETE FROM jr_profile_bootstrap WHERE owner=?',(owner,))
            self.existing_owners.add(owner)
            return result
        except TimeoutError:
            self.metrics.count('executor_timeouts');raise WorkTimeout('EXECUTOR_SATURATED') from None
        # Cancellation cannot stop a running thread. gate stays held until its
        # actual completion, so no retry may overlap the previous mutation.

    async def profile_work(self,owner,operation,*args):
        async with self.owner_locks[owner]:return await self.work(owner,operation,*args)

    def ingest(self, updates, observed=None):
        observed = time.time() if observed is None else observed
        if not isinstance(updates, list):
            self.metrics.count('invalid_update')
            return True
        count, size = self.db.execute('SELECT count(*),COALESCE(sum(length(data)),0) FROM jr_inbox').fetchone()
        if shutil.disk_usage(self.path.parent).free < 64*1024**2:
            self.metrics.count("low_disk")
            return False
        items = []
        packets = []
        for update in updates:
            if not isinstance(update, dict) or not _is_signed_int(update.get('update_id')):
                self.metrics.count('invalid_update')
                continue
            ident = update['update_id']
            if not valid_update(update):
                self.metrics.count('invalid_update')
                items.append((ident, None, None))
                continue
            try:
                packet = minimize(update)
                blob = self.central.pack(packet)
            except (TypeError, ValueError, RecursionError):
                self.metrics.count('invalid_update')
                items.append((ident, None, None))
                continue
            if len(blob) > 512 * 1024:
                self.metrics.count('invalid_update')
                items.append((ident, None, None))
                continue
            items.append((ident, packet, blob))
            packets.append((ident, blob))
        if count + len(packets) > self.config.inbox_count or size + sum(len(blob) for _, blob in packets) > self.config.inbox_bytes:
            self.metrics.count('backpressure')
            return False
        cursor = self.central.get('cursor')
        with self.db:
            for ident, update, blob in items:
                if cursor and observed - cursor[1] < 6 * 86400 and ident < cursor[0]:
                    continue
                if blob is not None:
                    owner = Accounts.private_sender(update.get('message'))
                    if owner:
                        inserted=self.db.execute('INSERT OR IGNORE INTO journal_accounts VALUES (?,0)', (owner,)).rowcount
                        if inserted:self.db.execute('INSERT OR IGNORE INTO jr_profile_bootstrap VALUES (?)',(owner,))
                    owner = owner or Accounts.callback_sender(update.get('callback_query'),self.bot_id)
                    event = update.get('business_connection') or next((update[n] for n in self.bot.UPDATES[2:] if n in update), {})
                    if not isinstance(event, dict):
                        event = {}
                    from control_plane import command
                    cp=command(update)
                    event_id = event.get('business_connection_id') if isinstance(event.get('business_connection_id'), str) else None
                    if event_id is None and isinstance(event.get('id'), str):
                        event_id = event.get('id')
                    event_chat = event.get('chat') if isinstance(event.get('chat'), dict) else {}
                    lane = self.central.index(('control_lane' if cp else 'ingress_lane', owner if owner else event_id))
                    scope = self.central.index(('ingress_scope', event_id, event_chat.get('id')))
                    event_text = event.get('text')
                    control = isinstance(event_text, str) and event_text.startswith(('/archive_consent ', '/archive_revoke ', '/probe_consent '))
                    self.db.execute('INSERT OR IGNORE INTO jr_inbox(id,data,received,expires,owner,lane,scope,control) VALUES (?,?,?,?,?,?,?,?)',
                                    (ident, blob, observed, observed+self.config.inbox_ttl, owner, lane, scope, 2 if cp else int(control)))
                    self.db.execute("INSERT OR IGNORE INTO jr_ingress VALUES (?,'PENDING',0,NULL,?)",(ident,observed+self.config.inbox_ttl))
                    self.metrics.count('accepted')
                self.central.put([ident+1, observed], 'cursor')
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

    def _notify_ingress_waiters(self):
        for waiter in list(getattr(self, 'ingress_waiters', ())):
            waiter.set()

    async def wait_ingress_idle(self, timeout=120):
        """Wait for durable ingress to drain using progress events, not polling.

        The timeout is only a deadlock guard; normal completion wakes waiters
        immediately after every resolved/expired row and surfaces a fatal runtime
        error instead of hiding it behind a generic timeout.
        """
        def has_rows():
            return self.db.execute('SELECT 1 FROM jr_inbox LIMIT 1').fetchone() is not None
        if not has_rows():
            return
        waiter = asyncio.Event()
        self.ingress_waiters.add(waiter)
        deadline = time.monotonic() + timeout
        try:
            while has_rows():
                if self.fatal is not None:
                    raise self.fatal
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('INGRESS_IDLE_TIMEOUT')
                waiter.clear()
                if not has_rows():
                    return
                await asyncio.wait_for(waiter.wait(), timeout=remaining)
        finally:
            self.ingress_waiters.discard(waiter)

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
        if connection is not None or self.recovery.account_only(update.get('update_id')):
            with self.db:self.db.execute('INSERT OR IGNORE INTO jr_route_recheck VALUES (?)',(key,))
        recheck=self.db.execute('SELECT 1 FROM jr_route_recheck WHERE connection=?',(key,)).fetchone()
        if row and connection is None and not recheck:
            return row[0], None
        if connection is None:
            try:connection = await self.api.call('getBusinessConnection', business_connection_id=cid)
            except self.bot.ApiError as error:error.method='getBusinessConnection';raise
        if not valid_connection(connection, cid):
            return None, None
        owner = connection['user']['id']
        if connection['id'] != cid or row and row[0] != owner or not self.db.execute('SELECT 1 FROM journal_accounts WHERE user_id=?', (owner,)).fetchone():
            return None, None
        # Публикуем маршрут только после commit профиля: отложенный handler
        # ещё не сохранил connection и не должен скрывать обязательный GET.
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

    async def process_row(self,row):
        ident,blob,received,expires,_owner,_due,attempts=row
        started=time.monotonic();category=operation_category.set('ingress');deadline_token=ingress_deadline.set(expires)
        self.handler_info[ident]={'since':started,'owner':_owner,'stage':'route'}
        with self.db:self.db.execute("UPDATE jr_ingress SET state='PROCESSING',started=?,reason=NULL WHERE id=?",(time.time(),ident))
        try:
            async with asyncio.timeout(self.config.handler_timeout):
                update=self.central.unpack(blob)
                from control_plane import command
                # Только новый control ingress. Старый PENDING мог уже commit
                # в profile outbox: он обязан пройти account_update дедупликацию.
                if command(update) and self.db.execute('SELECT control FROM jr_inbox WHERE id=?',(ident,)).fetchone()[0]==2:
                    self.control.enqueue(row,update);return
                owner,connection=await self.route(update)
                self.handler_info[ident]['owner']=owner;self.handler_info[ident]['stage']='account'
                if owner is not None:
                    with self.db:self.db.execute('UPDATE jr_inbox SET owner=? WHERE id=?',(owner,ident))
                if owner is not None:
                    if owner in self.handling_owners:
                        self.defer_ingress(row,'OWNER_BUSY',count=False);return
                    self.handling_owners.add(owner)
                    try:
                        async with self.owner_locks[owner]:
                            done=self.central.get('broadcast_update',ident)
                            if not done and Accounts.private_sender(update.get('message') or {})==owner:
                                from broadcast_audience import observe_private
                                await self.work(owner,observe_private,owner,received)
                        if (not done and Accounts.private_sender(update.get('message') or {}) == owner
                                and (update['message'].get('text') or '').strip() == '/connect'):
                            def active_connection(account):
                                store = account.store
                                return next((cid for cid in reversed(store.get('jn_connections') or [])
                                             if store.get('conn', cid) is True), None)
                            async with self.owner_locks[owner]:
                                cid = await self.work(owner, active_connection)
                            if cid:
                                try:
                                    await self.refresh_access(owner, cid, force=True)
                                except self.bot.ApiError:
                                    # Сводка явно указывает, что показывает последние полученные данные.
                                    self.metrics.count('connection_check_unavailable')
                        # Administrative audience/network work must never run
                        # under a profile lock, especially another owner's.
                        from journal_screen import clean_id
                        cleanup=clean_id(update.get('message') or {},owner,
                                         ('broadcast','broadcast_audience','broadcast_settings','broadcast_history','broadcast_diagnostics'))
                        seen_id=(update.get('message') or {}).get('message_id')
                        context=admin_event.set({'id':ident,'expires':expires,'reply':0,'cleanup':cleanup,'seen_id':seen_id})
                        account_only=self.recovery.account_only(ident)
                        try:handled=done or (False if account_only else await self.broadcast.handle(update))
                        finally:admin_event.reset(context)
                        revoked=None
                        if handled:
                            with self.db:self.central.put(True,'broadcast_update',ident,expires_at=int(time.time())+2*86400)
                            if cleanup and not done:
                                def queue_cleanup(account):
                                    with account.store.db:
                                        account.store.send("deleteMessage", chat_id=owner, message_id=cleanup)
                                await self.profile_work(owner, queue_cleanup)
                        else:revoked=await self.apply_event(owner,update,received,connection)
                        if connection is not None:
                            with self.db:
                                route_key=self.central.index(('business_route',connection['id']))
                                self.db.execute('INSERT OR IGNORE INTO journal_connections VALUES (?,?)',(route_key,owner))
                                self.db.execute('DELETE FROM jr_route_recheck WHERE connection=?',(route_key,))
                        if self.command_menu and 'message' in update:self.command_menu.ensure(owner,((update.get('message') or {}).get('from') or {}).get('language_code'))
                        self.existing_owners.add(owner);self.idle_until[owner]=0;self.maintenance_after[owner]=0
                        with self.db:self.db.execute('DELETE FROM jr_profile_bootstrap WHERE owner=?',(owner,))
                        if revoked:
                            chat,cid=revoked
                            revoked_rows=self.db.execute('SELECT id,data,received,expires,owner,due,attempts FROM jr_inbox WHERE scope=? AND control=0',(self.central.index(('ingress_scope',cid,chat)),)).fetchall()
                            for revoked_row in revoked_rows:self.recovery.resolve(revoked_row,'REVOKED','EXPLICIT_ACCESS_REVOKED')
                    finally:self.handling_owners.discard(owner)
                self.recovery.resolve(row,'APPLIED' if owner is not None else 'REJECTED','ACCOUNT_COMMIT' if owner is not None else 'ROUTE_REJECTED')
                self._notify_ingress_waiters()
                self.last_ingress_progress=time.time();self.metrics.count('processed' if owner is not None else 'rejected_ingress')
                self.metrics.sample('ingress_wait_seconds',max(0,time.time()-received))
        except asyncio.CancelledError:
            self.defer_ingress(row,'SHUTDOWN_CANCELLED',count=False);raise
        except (TimeoutError,WorkTimeout) as exc:
            self.metrics.count('handler_timeouts')
            self.defer_ingress(row,str(exc) if isinstance(exc,WorkTimeout) else 'HANDLER_TIMEOUT')
        except self.bot.ApiError as error:
            from ingress_recovery import classify
            method=getattr(error,'method','unknown');reason,action=classify(method,error.code,error.category)
            self.error(error)
            self.recovery.trace((*row,'PROCESSING',reason),self.central.unpack(blob),action.upper(),reason,method,error.code,error.category)
            if action=='reject_route' and self.handler_info[ident]['stage']=='route':
                # GET отказал до локальных эффектов; зависимые события тоже должны
                # пройти GET. Никакие профильные данные/разрешения не удаляются.
                self.recovery.resolve(row,'REJECTED',reason,method,error.code)
            elif action=='fatal':
                self.fatal=error;self.stopping.set();self.defer_ingress(row,reason,terminal=True)
            else:self.defer_ingress(row,reason,terminal=action in ('blocked','unknown'),retry_safe=action=='retry',retry_after=getattr(error,'retry',0))
        except Exception:
            self.metrics.count('handler_errors');self.defer_ingress(row,'HANDLER_FAILED')
        finally:
            self.handler_info.pop(ident,None);operation_category.reset(category);ingress_deadline.reset(deadline_token)
            self.metrics.sample('processing_seconds',time.monotonic()-started)

    def defer_ingress(self,row,reason,*,count=True,terminal=False,retry_safe=False,retry_after=0):
        ident=row[0];owner=(self.handler_info.get(ident) or {}).get('owner',row[4])
        running=any(v['owner']==owner and not v['export'] for v in self.pending_work.values())
        attempts=row[6]+int(count)
        state='UNKNOWN' if running and reason!='OWNER_BUSY' else 'TERMINAL' if terminal or attempts>=3 and not retry_safe else 'RETRY'
        with self.db:
            self.db.execute('UPDATE jr_inbox SET attempts=?,due=? WHERE id=?',(attempts,time.time()+max(retry_after,min(30,2**min(attempts,4))),ident))
            self.db.execute('UPDATE jr_ingress SET state=?,reason=? WHERE id=?',(state,reason,ident))

    async def apply_event(self,owner,update,received,connection):
        prepared=None
        for _ in range(3):
            def apply_prepared(account):
                search=account.store.search
                # Ремонт производного индекса выполняет writer после read-only
                # scan и только если payload не сменился за время вычисления.
                repairs=prepared.get('_runtime_repairs',[]) if prepared else []
                if repairs:
                    with account.store.db:
                        for version,payload in repairs:
                            removed=account.store.db.execute('DELETE FROM js_documents WHERE version=? AND payload=?',(version,payload)).rowcount
                            if removed and account.store.db.execute('SELECT count(*) FROM js_jobs').fetchone()[0]<512:
                                account.store.db.execute('INSERT OR IGNORE INTO js_jobs(version) VALUES (?)',(version,))
                                account.store.put('INDEX_REPAIR','js_error')
                search.runtime_defer_queries=True;search.runtime_prepared_query=prepared
                try:return self.apply(account,update,received,connection)
                finally:search.runtime_defer_queries=False;search.runtime_prepared_query=None
            try:
                async with self.owner_locks[owner]:return await self.work(owner,apply_prepared)
            except SearchQueryDeferred as request:
                # SQLite/ONNX scan использует отдельный read-only connection и
                # executor; транзакция ingress уже откатилась, locks отпущены.
                def compute(account,state=request.state):
                    search=account.store.search;db=account.store.db
                    if db.in_transaction:raise LockContractError('QUERY_TRANSACTION_ACTIVE')
                    db.execute('PRAGMA query_only=ON');search.index.readonly_query=True;search.index.query_corrupt=[]
                    try:
                        search.run_query(state)
                        repairs=[]
                        for version in search.index.query_corrupt:
                            row=db.execute('SELECT payload FROM js_documents WHERE version=?',(version,)).fetchone()
                            if row:repairs.append((version,row[0]))
                        state['_runtime_repairs']=repairs
                        if repairs:state['status'].update(state='DEGRADED',reason='INDEX_REPAIR')
                        return state
                    finally:search.index.readonly_query=False;db.execute('PRAGMA query_only=OFF')
                prepared=await self.work(owner,compute,export=True)
        raise WorkTimeout('SEARCH_REVISION_CHANGED')

    def apply(self, account, update, received, connection):
        store = account.store
        ident, owner = update['update_id'], store.get('owner')
        revoked = None
        private = update.get('message') if isinstance(update.get('message'), dict) else {}
        business = update.get('business_message') if isinstance(update.get('business_message'), dict) else {}
        private_text = private.get('text') if isinstance(private.get('text'), str) else ''
        business_text = business.get('text') if isinstance(business.get('text'), str) else ''
        owner_private = Accounts.private_sender(private) == owner
        counterparty = (business.get('from') if isinstance(business.get('from'), dict) else {})
        business_chat = business.get('chat') if isinstance(business.get('chat'), dict) else {}
        # Owner-only archive commands are only honored from the authenticated
        # private owner chat. In a business dialog only the counterparty's
        # explicit /archive_revoke withdraws their own consent; ordinary text
        # from either side must never resolve unrelated queued ingress rows.
        if owner_private and private_text.strip().startswith(('/archive_off ', '/archive_delete ')):
            try:
                chat = int(private_text.split()[1])
                if 0 < chat < 2**63:
                    revoked = (chat, store.archive.policy(owner, chat).get('cid'))
            except (ValueError, IndexError):
                pass
        elif (business_text.strip() == '/archive_revoke'
              and type(business_chat.get('id')) is int and 0 < business_chat['id'] < 2**63
              and counterparty.get('id') == business_chat.get('id')
              and not counterparty.get('is_bot') and not business.get('sender_business_bot')):
            chat = business_chat['id']
            revoked = (chat, store.archive.policy(owner, chat).get('cid'))
        with store.db:
            if store.get('account_update', ident):
                return
            boundary = store.archive.queue_boundary()
            private=update.get('message') or {}
            if Accounts.private_sender(private)==owner and isinstance((private.get('from')or{}).get('first_name'),str):
                store.put(private['from']['first_name'][:50],'briefing_name',owner)
            if connection is not None and 'business_connection' not in update:
                store.archive.access.remember(connection, received)
            import journal_screen
            original = update
            cleanup = journal_screen.clean_id(original.get('message') or {}, owner)
            update, screen = journal_screen.begin(store,owner,self.bot_id,update)
            if (update.get('message') or {}).get('text', '').strip() == '/runtime_status':
                # Ordinary users only receive per-profile queue counts, never another account.
                queued = store.db.execute('SELECT count(*) FROM queue').fetchone()[0]
                store.say(owner, f'Journal {self.bot.VERSION}. Ваша очередь: {queued}.')
            else:
                account.store.memory.last_reason=None
                parts=private.get('text', '').split()
                if len(parts)>1 and parts[0] in ('/archive_export','/archive_export_csv'):
                    store.say(owner, 'Запрос принят. Формирую архив.')
                self.bot.handle(store, update, None, lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError('Unresolved connection')),
                                account.diagnostics, received)
            # Command cleanup is queued once below after all handler replies;
            # the screen meta must not enqueue a duplicate delete job.
            if isinstance(screen, dict):
                screen["cleanup"] = None
            journal_screen.capture(store,owner,self.bot_id,boundary,screen)
            if cleanup:
                store.send("deleteMessage", chat_id=owner, message_id=cleanup)
            update = original
            reason=getattr(account.store.memory,"last_reason",None)
            if reason:self.metrics.count("memory_reason_"+reason)
            # The acknowledgement has its own short job; materialization is deferred.
            text = (update.get('message') or {}).get('text', '')
            priority = -10 if 'callback_query' in update else 0 if 'message' in update else 10
            store.db.execute('INSERT OR IGNORE INTO jr_priority SELECT id,?,? FROM queue WHERE id>?',
                             (priority, time.time(), boundary))
            if getattr(self.profiles.local,'deadline',None) is not None and time.time()>=self.profiles.local.deadline:
                raise WorkTimeout('INGRESS_RETENTION_EXCEEDED')
            store.put(True, 'account_update', ident, expires_at=int(time.time()) + 2 * 86400)
        if account.diagnostics:
            account.diagnostics.observe(store, update, received)
        return revoked

    def prepare(self, account):
        store = account.store
        now = time.time()
        self.outbox_states[store.get('owner')]=dict(store.db.execute('SELECT state,count(*) FROM jr_sends GROUP BY state'))
        stats = store.db.execute('SELECT count(*),MIN(p.created) FROM queue q LEFT JOIN jr_priority p ON p.id=q.id').fetchone()
        with self.metrics.lock:
            self.metrics.queues[store.get('owner')] = (stats[0], stats[1] or now)
        if store.get('ja_send_cooldown'):
            return None
        row = store.db.execute('''SELECT q.id,q.job,COALESCE(d.attempts,0),COALESCE(p.created,?)
            FROM queue q LEFT JOIN ja_delivery d ON d.id=q.id LEFT JOIN jr_priority p ON p.id=q.id
            WHERE (d.due IS NULL OR d.due<=?) AND NOT EXISTS (SELECT 1 FROM jr_sends sent WHERE sent.id=q.id AND sent.state IN ('SENDING','UNKNOWN')) AND NOT EXISTS (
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
        if '_journal_icon' in payload:payload={k:v for k,v in payload.items() if k!='_journal_icon'}
        started = time.monotonic()
        store = account.store
        if '_screen' in payload:
            from journal_screen import build
            rendered = build(store,store.get('owner'),self.bot_id,method,payload)
            if rendered is None:return None
            method,payload = rendered
        if '_story_epoch' in payload:
            owner = store.get("owner")
            state = self.story.vault.get(owner) if self.story else None
            if (not state or state["mode"] != "watch" or state["epoch"] != payload["_story_epoch"]
                    or payload["chat_id"] != owner or payload["_story_expiry"] <= time.time()):
                return None
            payload = {k:v for k,v in payload.items() if not k.startswith("_story_")}
        if method=='answerCallbackQuery':return method,{k:v for k,v in payload.items() if k!='_journal_owner'},None
        if '_journal_document' in payload:
            from journal_transport import document_upload
            upload = document_upload(payload)
            if upload is None:
                return None
            params = {'chat_id': payload['chat_id']}
            if isinstance(payload.get('caption'), str) and payload['caption']:
                params['caption'] = payload['caption']
            return 'sendDocument', params, upload
        if '_morning_briefing' in payload:
            # Создание UI-сессий/кнопок пишет state. Завершить короткую
            # транзакцию до возвращения в event loop и до внешнего HTTP.
            with store.db:return store.briefing.build(store.get('owner'),payload['_morning_briefing'])
        if '_deep_search' in payload:
            if not store.search.delivery_valid(store.get('owner'),payload['_deep_search']):return None
            payload={k:v for k,v in payload.items() if k!='_deep_search'}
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
        marker=account.store.unpack(blob)[1].get('_morning_briefing')
        if deadline and marker and not account.store.briefing.valid(account.store.get('owner'),marker):return False
        search_marker=account.store.unpack(blob)[1].get('_deep_search')
        if deadline and search_marker and not account.store.search.delivery_valid(account.store.get('owner'),search_marker):return False
        if deadline and not self.ui_valid(account.store,account.store.unpack(blob)[1]):return False
        row = account.store.db.execute('SELECT deadline,scope FROM ja_queue WHERE id=?', (job,)).fetchone()
        return (not deadline or not row or row[0] > time.time()
                and account.store.archive.access.allowed_scope(row[1]))

    def finish_send(self, account, item, error):
        store, job = account.store, item[0]
        if not self.valid(account, item, deadline=False):
            return
        with store.db:
            if store.unpack(item[1])[1].get('_morning_briefing'):
                sent=store.db.execute('SELECT state FROM jr_sends WHERE id=?',(job,)).fetchone()
                store.briefing.finish(job,error,bool(sent and sent[0]=='SENDING'))
            if error is not None and error.category in ('timeout','network','invalid_response'):
                store.db.execute("UPDATE jr_sends SET state='UNKNOWN',updated=? WHERE id=?",(time.time(),job))
                self.metrics.count('outbox_unknown_delivery');return
            if error is not None and error.code == 401:
                return
            if error is not None and (error.code == 429 or error.code >= 500 and item[2] < 4):
                delay = max(error.retry, 1 if error.code == 429 else 2**(item[2]+1)) + random.random()
                store.db.execute('REPLACE INTO ja_delivery VALUES (?,?,?)', (job, item[2]+(error.code != 429), int(time.time()+delay)+1))
                store.db.execute("UPDATE jr_sends SET state='RETRY',updated=? WHERE id=?",(time.time(),job))
                self.metrics.count('retries')
            else:
                if error:
                    self.metrics.count('terminal_failures')
                store.db.execute('DELETE FROM queue WHERE id=?', (job,))
                self.last_outbox_progress=time.time()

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
            try:connection = await self.api.call('getBusinessConnection', business_connection_id=cid)
            except self.bot.ApiError as error:error.method='getBusinessConnection';raise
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
                method,params,upload=built
                def claim_send(account):
                    if not self.valid(account,item):return False
                    refreshed=self.build(account,item) if account.store.unpack(item[1])[1].get('_morning_briefing') else True
                    if not refreshed:return False
                    with account.store.db:
                        account.store.db.execute("INSERT INTO jr_sends VALUES (?,'SENDING',?,?) ON CONFLICT(id) DO UPDATE SET state='SENDING',run=excluded.run,updated=excluded.updated",(item[0],self.boot_id,time.time()))
                    return refreshed
                claimed=await self.profile_work(owner,claim_send)
                if not claimed:return
                if isinstance(claimed,tuple):method,params,upload=claimed
                error = None
                try:
                    self.metrics.sample('send_wait_seconds', max(0, time.time()-item[3]))
                    self.send_after[owner] = time.time()+1
                    try:
                        raw=item[5]
                        if method in ('sendMessage','editMessageText','editMessageCaption'):
                            async def still_valid():
                                return await self.work(owner,self.valid,item)
                            semantic='morning' if '_morning_briefing' in raw else raw.get('_journal_icon')
                            if not semantic:
                                from journal_icons import payload_icon
                                semantic=payload_icon(params,raw)
                            result=await self.icons.send(self.api.call,self.bot.ApiError,method,params,upload,still_valid,semantic=semantic)
                        else:
                            result=await self.api.call(method, _upload=upload, **params)
                    except self.bot.ApiError as initial:
                        if initial.code != 400 or not await self.work(owner, self.valid, item):
                            raise
                        if method in ('editMessageText','editMessageCaption','editMessageReplyMarkup'):
                            result=None
                            if initial.category=='edit_unavailable' and method=='editMessageText':
                                def fallback(account):
                                    store=account.store
                                    if not self.valid(account,item):return None
                                    raw=store.unpack(item[1])[1];marker=raw.get('_deep_search')
                                    with store.db:
                                        if marker and not store.search.claim_fallback(owner,marker):return None
                                        if not marker and '_screen' not in raw:return None
                                        if '_screen' in raw:
                                            if raw['_screen'].get('replacement'):return None
                                            raw['_screen']['replacement']=True
                                        raw=dict(raw);raw.pop('message_id',None)
                                        blob=store.pack(('sendMessage',raw))
                                        store.db.execute('UPDATE queue SET job=? WHERE id=?',(blob,item[0]))
                                    replacement=(*item[:1],blob,*item[2:4],'sendMessage',raw,False)
                                    return replacement,self.build(account,replacement)
                                replacement=await self.profile_work(owner,fallback)
                                if replacement:
                                    item,built=replacement
                                    if built:
                                        method,params,upload=built
                                        result=await self.icons.send(self.api.call,self.bot.ApiError,method,params,upload,still_valid,semantic=semantic)
                            elif initial.category=='message_not_modified' and '_screen' in item[5]:
                                result={'chat':{'id':owner},'message_id':params['message_id']}
                        elif method=='deleteMessage':
                            result=None
                        elif upload and method != 'sendDocument':
                            result=await self.api.call(method, **params)
                        elif method not in ('sendMessage','answerCallbackQuery'):
                            result=await self.api.call('sendMessage', chat_id=owner,
                                                text='Telegram не смог отправить вложение или экспорт.')
                        else:
                            raise
                    if '_screen' in item[5] and result:
                        def save_screen(account):
                            from journal_screen import delivered
                            with account.store.db:
                                delivered(account.store,owner,self.bot_id,item[5]['_screen'],params,result)
                        await self.profile_work(owner,save_screen)
                    elif result and method in ('sendMessage','sendPhoto','sendVideo','sendDocument',
                                               'sendAudio','sendVoice','sendAnimation','sendMediaGroup'):
                        # A standalone message below the interface makes the
                        # old screen stale; the next screen opens below it.
                        def save_external(account):
                            from journal_screen import external_delivered
                            with account.store.db:
                                external_delivered(account.store,owner,self.bot_id,method,result)
                        await self.profile_work(owner,save_external)
                    marker=item[5].get('_deep_search')
                    if marker and result is not None:
                        def remember_card(account):
                            with account.store.db:account.store.search.delivered(owner,marker,result)
                        await self.profile_work(owner,remember_card)
                except asyncio.CancelledError:
                    def uncertain(account):
                        with account.store.db:account.store.db.execute("UPDATE jr_sends SET state='UNKNOWN',updated=? WHERE id=?",(time.time(),item[0]))
                    await self.profile_work(owner,uncertain)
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
        return account.store.archive.candidate(self.path.parent)

    async def download(self, owner):
        async with self.owner_locks[owner]:
            candidate = await self.work(owner, self.media_candidate)
        if not candidate:
            return
        version, file_id, budget = candidate
        requested = budget
        budget,charge = self.media_budget.claim(requested)
        if not budget:
            self.metrics.count('media_global_budget')
            async with self.owner_locks[owner]:
                await self.work(owner, lambda account: account.store.archive.defer_capacity(version))
            return
        try:
            if budget < requested:
                size = await self.work(owner, lambda account: (account.store.archive.version(version) or {}).get("file_size"))
                if size and size > budget:
                    async with self.owner_locks[owner]:
                        await self.work(owner, lambda account: account.store.archive.defer_capacity(version))
                    return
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
            voice_queue = dict(account.store.db.execute("SELECT state,count(*) FROM jv_jobs GROUP BY state"))
        self.voice.record_owner_state(owner, voice_queue, account.store.memory.diagnostics(owner))
        wait = account.store.memory.step(now)
        account.store.briefing.schedule(owner,now)
        self.intelligence.queues[owner]=account.store.intelligence.stats()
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
        locks=lock_snapshot(self.owner_locks)
        duration=max((time.monotonic()-v['since'] for v in self.handler_info.values()),default=0.)
        executor_age=max((time.monotonic()-v['since'] for v in self.pending_work.values()),default=0.)
        states=dict(self.db.execute('SELECT state,count(*) FROM jr_ingress x JOIN jr_inbox q ON q.id=x.id GROUP BY state'))
        reasons=[]
        if count and now-(self.last_ingress_progress or self.boot)>15 and report['oldest_age']>120:reasons.append('INGRESS_STALLED')
        if self.metrics.counts['expired_ingress']:reasons.append('INGRESS_RETENTION_EXCEEDED')
        if self.metrics.counts['control_expired']:reasons.append('CONTROL_RETENTION_EXCEEDED')
        if duration>self.config.handler_timeout:reasons.append('HANDLER_TIMEOUT')
        if locks['waiters'] and locks['longest_hold_seconds']>8:reasons.append('LOCK_WAIT_EXCEEDED')
        if executor_age>self.config.work_timeout:reasons.append('EXECUTOR_SATURATED')
        recovery=self.recovery.snapshot()
        if states.get('TERMINAL'):reasons.append('INGRESS_TERMINAL')
        if states.get('UNKNOWN'):reasons.append('INGRESS_UNKNOWN')
        if report['external_api_stale']:reasons.append('EXTERNAL_API_UNAVAILABLE')
        unknown=sum(v.get('UNKNOWN',0) for v in self.outbox_states.values())+self.control.snapshot()['states'].get('UNKNOWN',0)
        if unknown:reasons.append('OUTBOX_UNKNOWN_DELIVERY')
        if report['outbox']['count'] and now-self.last_outbox_progress>120:reasons.append('OUTBOX_STALLED')
        if self.search.failures:reasons.append('BACKGROUND_WORKER_FAILED')
        voice_report=self._final_voice if hasattr(self,'_final_voice') else self.voice.snapshot()
        if self.requires_hard_exit:reasons.append('SHUTDOWN_TIMEOUT')
        internal=now-self.heartbeat>=10 or any(r not in ('EXTERNAL_API_UNAVAILABLE','OUTBOX_UNKNOWN_DELIVERY','BACKGROUND_WORKER_FAILED') and not (r in ('INGRESS_TERMINAL','INGRESS_UNKNOWN','INGRESS_STALLED') and recovery['isolated'] and now-self.control.probe_at<10) for r in reasons)
        if count and report['oldest_age']>=120 and recovery['progressing'] and not recovery['blocked_lanes']:
            report['healthy']=now-self.heartbeat<10 and not self.metrics.counts['expired_ingress']
        if recovery['isolated'] and now-self.control.probe_at<10 and not internal:
            report['healthy']=now-self.heartbeat<10 and not self.metrics.counts['expired_ingress']
        report['healthy']=report['healthy'] and not internal and self.shutdown_status=='RUNNING'
        state=('UNHEALTHY' if internal else 'DEGRADED' if recovery['blocked_lanes'] else 'RECOVERING' if count and recovery['progressing'] else
               'STARTING' if not self.last_poll and now-self.boot<20 else 'DEGRADED' if reasons else 'HEALTHY')
        report.update(health_version=4,control_plane=self.control.snapshot(),readiness=self.recovery.readiness(),pipeline_probe_at=self.recovery.pipeline_at,recovery=recovery,safe_operational=not internal,state=state,reasons=reasons,process_liveness=True,
            scheduler_liveness=now-self.heartbeat<10,ingress_progress={'processed':self.metrics.counts['processed'],
            'seconds_since_progress':now-self.last_ingress_progress,'states':states},oldest_ingress_age=report['oldest_age'],
            handler_duration=duration,blocked_lanes=recovery['blocked_lanes'],
            executor_saturation={'pending':len(self.pending_work),'oldest_seconds':executor_age},lock_wait=locks['waiters'],lock_hold=locks,
            outbox_progress={'seconds_since_progress':now-self.last_outbox_progress,'unknown_delivery':unknown},
            external_api_status='STALE' if report['external_api_stale'] else 'AVAILABLE',shutdown_status=self.shutdown_status,
            thread_count=threading.active_count(),file_descriptors=len(list(Path('/proc/self/fd').iterdir())) if Path('/proc/self/fd').exists() else None)
        if not count:self.recovering=False
        report['voice']=voice_report
        report['subsystem_status']={'voice':voice_report.get('subsystem_status','DEGRADED')}
        report['degraded_subsystems']=['voice'] if voice_report.get('degraded') else []
        if voice_report.get('degraded'):
            report['voice_health']='DEGRADED'
        else:
            report['voice_health']='HEALTHY'
        report['search']=self.search.snapshot()
        report['story_insights'] = self.story.health() if self.story else {"enabled":False}
        report['intelligence']=self.intelligence.snapshot()
        report['voice_status']=report['voice']
        report['search_index_status']=report['search']
        report['deployment_reader']={'status':self.broadcast.deployment_inbox.status}
        report['broadcast_status']={'campaigns':dict(self.db.execute('SELECT state,count(*) FROM jb_campaigns GROUP BY state')),
            'delivery':dict(self.db.execute('SELECT status,count(*) FROM jb_deliveries GROUP BY status')),
            'worker_active':bool(self.broadcast.task and not self.broadcast.task.done())}
        target = self.path.parent / '.journal-health.json'
        temporary = target.with_suffix('.tmp')
        temporary.write_text(json.dumps(report))
        temporary.chmod(0o600)
        temporary.replace(target)
        return report

    async def schedule(self):
        while not self.stopping.is_set():
            self.heartbeat = time.time()
            if time.time()>=self.next_reconcile:
                if self.reconcile_task is None or self.reconcile_task.done():self.reconcile_task=self.spawn(self.recovery.reconcile())
                self.next_reconcile=time.time()+1
                if self.canary_task is None or self.canary_task.done():self.canary_task=self.spawn(self.recovery.canary())

            self.control.tick()
            # Expiry is an explicit privacy limit, reported as a fault, never silent success.
            with self.db:
                self.db.execute('DELETE FROM jr_ingress WHERE expires<=?',(time.time(),))
                self.db.execute('DELETE FROM jr_admin_effects WHERE expires<=?',(time.time(),))
                expired_rows=self.db.execute('SELECT id,data,received,expires,owner,due,attempts FROM jr_inbox WHERE expires<=?',(time.time(),)).fetchall()
                for expired_row in expired_rows:self.recovery.resolve(expired_row,'EXPIRED','TTL_EXPIRED')
                expired=len(expired_rows)
            if expired:
                self._notify_ingress_waiters()
            if expired:
                self.metrics.count('expired_ingress', expired)
                print('runtime: ingress_retention_exceeded', flush=True)
            rows = self.db.execute('''SELECT q.id,q.data,q.received,q.expires,q.owner,q.due,q.attempts FROM jr_inbox q
                WHERE q.due<=? AND NOT EXISTS(SELECT 1 FROM jr_ingress x WHERE x.id=q.id AND x.state IN ('TERMINAL','UNKNOWN','PROCESSING')) AND NOT EXISTS(SELECT 1 FROM jr_inbox old WHERE old.lane=q.lane AND old.id<q.id)
                ORDER BY q.id''', (time.time(),)).fetchall()
            for row in rows:
                route_owner=row[4]
                if route_owner is None:
                    update=self.central.unpack(row[1]);event=next((update[n] for n in self.bot.UPDATES[2:] if n in update),{})
                    connection=event.get('business_connection_id')
                    known=self.db.execute('SELECT user_id FROM journal_connections WHERE connection=?',(self.central.index(('business_route',connection)),)).fetchone() if connection else None
                    route_owner=known[0] if known else None
                if self.db.execute('SELECT control FROM jr_inbox WHERE id=?',(row[0],)).fetchone()[0]==2:
                    try:
                        self.control.enqueue(row,self.central.unpack(row[1]))
                    except Exception:
                        self.metrics.count('control_errors')
                        try:self.recovery.resolve(row,'REJECTED','CONTROL_AUTH_FAILED')
                        except Exception:self.metrics.count('control_resolve_errors')
                    continue
                if route_owner in self.handling_owners or route_owner is not None and route_owner in self.admitted.values() or any(v['owner']==route_owner and not v['export'] for v in self.pending_work.values()):continue
                if row[0] in self.handling or len(self.handling) >= self.config.workers:
                    continue
                self.handling.add(row[0])
                self.admitted[row[0]]=route_owner
                task=self.spawn(self.process_row(row),self.handling,row[0])
                task.add_done_callback(lambda _t,key=row[0]:self.admitted.pop(key,None))
            # Read-only control не должен открывать N новых профилей в фоне.
            # Первый обычный account handler создаст профиль и снимет bootstrap.
            owners = [r[0] for r in self.db.execute('SELECT user_id FROM journal_accounts a WHERE NOT EXISTS(SELECT 1 FROM jr_profile_bootstrap b WHERE b.owner=a.user_id) ORDER BY next_tick,user_id')]
            available=[o for o in owners if not any(v['owner']==o and not v['export'] for v in self.pending_work.values())]
            self.voice.schedule_many(available)
            if time.time()>=self.next_voice_notice:
                try:
                    self.voice.check_notifications()
                except Exception:
                    self.metrics.count('voice_notice_errors')
                self.next_voice_notice=time.time()+15
            self.intelligence.schedule_many([o for o in available if o not in self.handling_owners])
            self.search.schedule_many([o for o in available if o not in self.handling_owners])
            self.broadcast.schedule_tick()
            for owner in available:
                if owner not in self.control.active and owner not in self.sending and len(self.sending) < self.config.senders and max(self.send_after[owner], self.idle_until[owner]) <= time.time():
                    self.sending.add(owner)
                    self.last_scan[owner] = time.time()
                    self.spawn(self.deliver(owner), self.sending, owner)
                    with self.db:
                        self.db.execute('UPDATE journal_accounts SET next_tick=? WHERE user_id=?', (int(time.time()*1000), owner))
                if owner not in self.downloading and len(self.downloading) < self.config.media and self.last_scan[('media', owner)] < time.time()-1:
                    self.downloading.add(owner)
                    self.last_scan[('media', owner)] = time.time()
                    self.spawn(self.download(owner), self.downloading, owner)
                if owner not in self.maintaining and self.maintenance_after[owner] <= time.time():
                    self.maintenance_after[owner] = time.time()+1
                    async def maintain(o=owner):
                        async with self.owner_locks[o]:
                            delay = await self.work(o, self.maintenance)
                        self.maintenance_after[o] = time.time()+delay
                    # Maintenance shares handler budget, never creates N pending executor jobs.
                    if len(self.tasks) < self.config.workers+self.config.senders+self.config.media+2:
                        self.maintaining.add(owner)
                        self.spawn(maintain(),self.maintaining,owner)
            if time.time() >= self.next_health:
                self.health()
                self.next_health = time.time()+5
            await asyncio.sleep(.02)

    async def shutdown(self):
        self.shutdown_status='DRAINING';deadline=time.monotonic()+self.config.shutdown_timeout
        pending=list(self.tasks)
        for task in (self.broadcast.task,self.broadcast.deployment_task):
            if task and task not in pending:pending.append(task)
        if pending:
            _,left=await asyncio.wait(pending,timeout=min(2,max(0,deadline-time.monotonic())))
            for task in left:task.cancel()
            if left:await asyncio.wait(left,timeout=min(2,max(0,deadline-time.monotonic())))
        # Wait on raw executor futures, never treat cancelled asyncio wrappers as stopped threads.
        while self.pending_work and time.monotonic()<deadline-4:await asyncio.sleep(.02)
        busy={v['pool'] for v in self.pending_work.values()}
        self.requires_hard_exit=bool(busy) or any(not t.done() for t in pending)
        for pool,count in ((self.pool,self.config.workers),(self.primary_pool,1),*((p,1) for p in self.export_pools)):
            if pool not in busy:
                barrier=threading.Barrier(count)
                def close_worker():
                    self.profiles.close_local();barrier.wait(timeout=2)
                futures=[asyncio.wrap_future(pool.submit(close_worker)) for _ in range(count)]
                _,left=await asyncio.wait(futures,timeout=max(.05,min(3,deadline-time.monotonic())))
                if left:self.requires_hard_exit=True
            pool.shutdown(wait=False,cancel_futures=True)
        if self.recovery.probe_future and not self.recovery.probe_future.done():self.requires_hard_exit=True
        self.recovery.probe_pool.shutdown(wait=False,cancel_futures=True)
        self._final_voice=self.voice.snapshot()
        for close in (self.intelligence.close,self.voice.close,self.search.close,self.api.close):
            try:
                async with asyncio.timeout(max(.05,deadline-time.monotonic())):await close()
            except (Exception,asyncio.CancelledError):self.requires_hard_exit=True
        self.shutdown_status='SHUTDOWN_TIMEOUT' if self.requires_hard_exit else 'STOPPED'
        try:self.health()
        finally:self.db.close()

    async def run(self):
        story_task = asyncio.create_task(self.story.loop()) if self.story else None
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
            if story_task:
                story_task.cancel()
                await asyncio.gather(story_task,return_exceptions=True)
                await self.story.stop()
            await self.shutdown()
            if self.story:
                self.story.vault.db.close()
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
        if runtime.requires_hard_exit:
            print('runtime: SHUTDOWN_TIMEOUT; durable state retained; controlled exit 70',flush=True)
            os._exit(70)
