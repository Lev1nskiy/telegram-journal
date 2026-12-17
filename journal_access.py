"""Telegram connection facts and automatic archive discovery, within one profile.

The HTTP Bot API does not expose BusinessBotRecipients. This is a record of
observed connections/dialogs, never a second Telegram chat allowlist.
"""

DEFAULT_RETENTION_DAYS = 30
DEFAULTS = {
    'journal': True, 'edit_notifications': True, 'delete_notifications': True,
    'own_edit_notifications': False, 'ordinary_media': True, 'search': True,
    'files': True, 'zip_export': True, 'csv_export': True, 'memory': True,
    'retention_days': DEFAULT_RETENTION_DAYS,
}


def valid_connection(connection, cid, owner=None):
    if not isinstance(connection, dict):
        return False
    user = connection.get('user') or {}
    if not isinstance(user, dict):
        return False
    rights = connection.get('rights')
    return (isinstance(cid, str) and 0 < len(cid) <= 256 and connection.get('id') == cid
            and type(user.get('id')) is int and 0 < user['id'] < 2**63
            and (owner is None or user['id'] == owner)
            and type(connection.get('is_enabled')) is bool
            and (rights is None or isinstance(rights, dict)
                 and all(type(value) is bool for value in rights.values()))
            and ('user_chat_id' not in connection or type(connection['user_chat_id']) is int))


class NativeAccess:
    def __init__(self, store):
        from contact_directory import ContactDirectory
        self.store, self.db = store, store.db
        self.db.execute('CREATE TABLE IF NOT EXISTS jn_dialogs(scope BLOB PRIMARY KEY, data BLOB NOT NULL)')
        self.directory = ContactDirectory(self)

    def connected(self, cid):
        # Old conn booleans remain readable; never invent a connection for old data.
        return self.store.get('conn', cid) is True

    def connection_status(self, cid):
        if not cid:
            return 'unknown'
        val = self.store.get('conn', cid)
        if val is True:
            return 'connected'
        if val is False:
            return 'disconnected'
        return 'unknown'

    def remember(self, connection, observed):
        if not isinstance(connection, dict):
            return False
        owner = self.store.get('owner')
        cid = connection.get('id')
        if not valid_connection(connection, cid, owner):
            return False
        known = self.store.get('jn_connections') or []
        search_access_changed=self.store.get('conn',cid) is not connection['is_enabled']
        # Telegram permits one connected business bot per account. Explicit new
        # connection facts supersede previously observed connections of this owner.
        if connection['is_enabled']:
            for old in known:
                if old != cid:
                    search_access_changed |= self.store.get('conn',old) is True
                    self.store.put(False, 'conn', old)
                    self.cancel_connection(old)
        if cid not in known:
            self.store.put([*known, cid], 'jn_connections')
        self.store.put(connection['is_enabled'], 'conn', cid)
        self.store.put({**connection, 'observed_at': int(observed)}, 'jn_connection', cid)
        if not connection['is_enabled']:
            self.cancel_connection(cid)
        if search_access_changed and getattr(self.store.search,'deep',False):
            self.store.search.index.access_changed()
        return True

    def cancel_connection(self, cid):
        for (scope, blob) in self.db.execute('SELECT scope,data FROM jn_dialogs').fetchall():
            if self.store.unpack(blob)['cid'] == cid:
                self.db.execute('DELETE FROM queue WHERE id IN (SELECT id FROM ja_queue WHERE scope=?)', (scope,))
                self.directory.revoke(scope)
        # Also cover pre-2.4.3 queues, without rewriting any old archive records.
        for (scope, blob) in self.db.execute('SELECT scope,observation FROM ja_messages GROUP BY scope').fetchall():
            if self.store.unpack(blob)['business_connection_id'] == cid:
                self.db.execute('DELETE FROM queue WHERE id IN (SELECT id FROM ja_queue WHERE scope=?)', (scope,))
                self.directory.revoke(scope)
        self.store.forget('ja_search', self.store.get('owner'))

    def discover(self, owner, msg, now):
        cid, chat = msg['business_connection_id'], msg['chat']['id']
        scope = self.store.archive.scope(owner, chat)
        if not self.connected(cid):
            return {}
        policy = self.store.archive.policy(owner, chat)
        if not policy:
            # Explicit legacy pending offers keep their existing boundary. New
            # dialogs require no offer/confirmation round trip.
            if self.store.get('ja_offer', owner, chat):
                return {}
            policy = {'mode': 'active', 'cid': cid, 'since': 0,
                      'days': DEFAULT_RETENTION_DAYS, 'source': 'telegram_native',
                      'discovered_at': int(now)}
            self.store.put(policy, 'ja_policy', owner, chat)
            # Memory is a permanent core feature: a newly allowed dialog is always
            # analysed. This marker is only the lower time bound of the scope and is
            # never a per-dialog switch. Pre-2.4.5.1 opt-out keys are ignored, not read.
            if self.store.memory:
                self.store.put(msg.get('date') or int(now), 'memory_enabled', owner, chat)
        elif policy.get('mode') != 'active':
            # Missing policy is different from a historical explicit revocation.
            return {}
        elif policy.get('cid') != cid:
            current_cid = policy.get('cid')
            if policy.get('since', 0) > 0 and type(msg.get('date')) is int and msg['date'] < policy['since']:
                return {}
            if self.connected(current_cid):
                # A migrated 2.4.2 boolean may be stale: a verified new
                # connection snapshot supersedes it, a bare message never does.
                fact = self.store.get('jn_connection', cid) or {}
                current_fact = self.store.get('jn_connection', current_cid) or {}
                fact_ok = valid_connection(fact, cid, owner) and fact['is_enabled']
                current_ok = valid_connection(current_fact, current_cid, owner)
                stale_old = fact_ok and current_ok and fact.get('observed_at', 0) < current_fact.get('observed_at', 0)
                if not fact_ok or stale_old:
                    if not stale_old:
                        self.store.put({'observed_at': int(now), 'reason': 'unverified_connection_change'},
                                       'ja_conn_mismatch', owner, chat)
                    return {}
                self.store.put(False, 'conn', current_cid)
                self.cancel_connection(current_cid)
            policy = {**policy, 'cid': cid}
            self.store.put(policy, 'ja_policy', owner, chat)
            self.store.forget('ja_conn_mismatch', owner, chat)
        self.db.execute('INSERT INTO jn_dialogs VALUES (?,?) ON CONFLICT(scope) DO UPDATE SET data=excluded.data',
                        (scope, self.store.pack({'owner': owner, 'chat': chat, 'cid': cid,
                                                 'observed_at': int(now)})))
        return policy

    def allowed(self, owner, chat):
        policy = self.store.archive.policy(owner, chat)
        return (self.store.get('owner') == owner and policy.get('mode') == 'active'
                and self.connected(policy.get('cid')))

    def allowed_scope(self, scope):
        context = self.scope_context(scope)
        if context:
            return self.allowed(context['owner'], context['chat'])
        # Some legacy control jobs have no reversible dialog context. Preserve
        # them in a normal migration, but a known disablement fails closed.
        return all(self.connected(cid) for cid in (self.store.get('jn_connections') or []))

    def scope_context(self, scope):
        row = self.db.execute('SELECT data FROM jn_dialogs WHERE scope=?', (scope,)).fetchone()
        if row:
            return self.store.unpack(row[0])
        row = self.db.execute('SELECT observation FROM ja_messages WHERE scope=? LIMIT 1', (scope,)).fetchone()
        if row:
            data = self.store.unpack(row[0])
            return {'owner': self.store.get('owner'), 'chat': data['chat_id'],
                    'cid': self.store.archive.policy(self.store.get('owner'), data['chat_id']).get('cid')}
        return None

    def summary(self):
        known = self.store.get('jn_connections') or []
        if not known:
            known = list({row['cid'] for row in self.dialogs()})
        if not known:
            return 'Сведения о подключении ещё не получены. После сохранения настроек открой /connect.'
        active = sum(self.connected(cid) for cid in known)
        next_step = ('/dialogs — обнаруженные диалоги.' if active else
                     'Проверь, включён ли бот в Telegram Business, затем открой /connect.')
        return f'По полученным данным подключений активно: {active}. ' + next_step

    def dialogs(self, limit=31):
        result = {}
        for (blob,) in self.db.execute('SELECT data FROM jn_dialogs ORDER BY rowid DESC LIMIT ?', (limit,)):
            data = self.store.unpack(blob)
            result[data['chat']] = data
        # Old archives need no fresh traffic to appear in the product's list.
        for (blob,) in self.db.execute('SELECT observation FROM ja_messages GROUP BY scope ORDER BY MAX(sent_sort) DESC LIMIT ?', (limit,)):
            data = self.store.unpack(blob)
            result.setdefault(data['chat_id'], {'owner': self.store.get('owner'), 'chat': data['chat_id'],
                                                'cid': data['business_connection_id']})
        return list(result.values())[:limit]
