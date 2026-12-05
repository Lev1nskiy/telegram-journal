"""Разрешённый контекст и bounded shadow jobs; источником истины остаётся архив."""
import hashlib,json,re,time
from dialogue_state import reply_or_topic_score


CONTEXT_STOP={'для','что','это','как','там','вот','еще','теперь','потом','тогда','нужно','давай','можно','только'}

def words(text):return set(re.findall(r'[а-яa-z0-9]{3,}',text.casefold().replace('ё','е')))-CONTEXT_STOP
def body(source):return source['data'].get('message_text') or source.get('transcript') or ''


class ContextBuilder:
    def __init__(self,store,max_messages=10,max_bytes=4096):
        self.store=store;self.max_messages=min(30,max(3,max_messages));self.max_bytes=min(8192,max(512,max_bytes))

    def build(self,version,now=None):
        now=time.time() if now is None else now;index=self.store.search.index;current=index.read_source(version,now)
        if not current or current['version']!=current['latest'] or not body(current).strip():return None
        owner=self.store.get('owner');data=current['data'];stamp=data['sent_at'];topic=words(body(current))
        observed_at=data.get('edited_at') or stamp
        position=(stamp,data['message_id'])
        scope=bytes.fromhex(current['scope'])
        rows=self.store.db.execute('''SELECT latest FROM ja_messages WHERE scope=? AND retain_until>?
          AND (sent_sort,id)<=(?,?) ORDER BY sent_sort DESC,id DESC LIMIT 30''',(scope,now,stamp,current['ident'])).fetchall()
        reply=data.get('reply_to_message_id')
        if type(reply) is int:
            identity=self.store.index(('ja_message',owner,data['business_connection_id'],current['chat'],reply))
            parent=self.store.db.execute('SELECT latest FROM ja_messages WHERE identity=? AND scope=? AND retain_until>? AND (sent_sort,id)<(?,?)',
                (identity,scope,now,stamp,current['ident'])).fetchone()
            if parent and parent not in rows:rows.append(parent)
        ranked=[]
        for (candidate,) in rows:
            source=index.read_source(candidate,now)
            if not source or source['scope']!=current['scope'] or not body(source).strip():continue
            previous=source['data']
            if (previous['sent_at'],previous['message_id'])>=position or (previous.get('edited_at') or previous['sent_at'])>observed_at:
                continue
            age=stamp-previous['sent_at']
            overlap=len(topic&words(body(source)))
            # Явный reply имеет приоритет. Без отсылки/лексического подтверждения
            # не вытаскиваем произвольные старые реплики из другой темы.
            explicit=reply is not None and source['data'].get('message_id')==reply
            score=reply_or_topic_score(explicit=explicit,overlap=overlap,age=age)
            if score is None:continue
            ranked.append((explicit,score,source['data']['sent_at'],source))
        context=[current]
        for _,_,_,source in sorted(ranked,key=lambda v:v[:3],reverse=True):
            if len(context)>=self.max_messages:break
            if sum(len(body(v).encode()) for v in context)+len(body(source).encode())>self.max_bytes:continue
            context.append(source)
        context.sort(key=lambda v:(v['data']['sent_at'],v['version']))
        context=[v for v in context if v['version']!=current['version']]+[current]
        messages=[];references={}
        for i,source in enumerate(context):
            ref='m'+str(i+1);sender=source['data'].get('sender_id')
            role='owner' if sender==owner else 'peer' if sender==current['chat'] else 'unknown'
            text=body(source).encode()[:self.max_bytes].decode('utf-8',errors='ignore')
            messages.append(dict(ref=ref,role=role,text=text,offset=source['data']['sent_at']-stamp))
            references[ref]=(source['version'],source['digest'])
        by_message={source['data']['message_id']:'m'+str(i+1) for i,source in enumerate(context)}
        for source,entry in zip(context,messages):
            linked=by_message.get(source['data'].get('reply_to_message_id'))
            if linked:entry['reply_to']=linked
        tasks=[];task_refs={}
        for item in sorted(self.store.memory.rows(owner,current['chat'],active=True),key=lambda v:v.get('updated_at',0),reverse=True)[:4]:
            if item.get('deadline',0)<=now or not self.store.memory.active(owner,item):continue
            ref='t'+str(len(tasks)+1);task_refs[ref]=(item['id'],item['revision'])
            tasks.append(dict(ref=ref,action=item['body'][:300],status=item['status']))
        value=dict(messages=messages,allowed_refs=list(references),task_refs=list(task_refs),tasks=tasks,
                   timestamp=stamp,timezone=self.store.memory.zone(owner))
        snapshot=dict(owner=owner,chat=current['chat'],source=version,references=references,tasks=task_refs,
                      expires=min(v['expires'] for v in context),context=value)
        snapshot['digest']=hashlib.sha256(json.dumps([references,task_refs],sort_keys=True).encode()).hexdigest()
        return snapshot

    def valid(self,snapshot,now=None):
        now=time.time() if now is None else now
        if self.store.get('owner')!=snapshot['owner'] or snapshot['expires']<=now:return False
        for version,digest in snapshot['references'].values():
            source=self.store.search.index.read_source(version,now)
            if not source or source['version']!=source['latest'] or source['digest']!=digest or source['chat']!=snapshot['chat']:return False
        for ident,revision in snapshot['tasks'].values():
            item=self.store.memory.get_task(snapshot['owner'],ident)
            if not item or item['revision']!=revision or item['chat']!=snapshot['chat'] or item.get('deadline',0)<=now or item.get('status') not in ('PENDING','NEEDS_CONFIRMATION','SCHEDULED') or not self.store.memory.active(snapshot['owner'],item):return False
        return True


class SourceJobs:
    def __init__(self,store,mode='BASELINE'):
        self.store=store;self.builder=ContextBuilder(store)
        store.db.executescript('''CREATE TABLE IF NOT EXISTS ji_control(mode TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS ji_jobs(source INTEGER PRIMARY KEY,state TEXT NOT NULL,due REAL NOT NULL,expires REAL NOT NULL);
          CREATE TABLE IF NOT EXISTS ji_results(source INTEGER PRIMARY KEY,key BLOB NOT NULL);
          CREATE TABLE IF NOT EXISTS ji_evidence(source INTEGER NOT NULL,key BLOB NOT NULL,PRIMARY KEY(source,key));
          DROP TRIGGER IF EXISTS ji_source_deleted;
          CREATE TRIGGER IF NOT EXISTS ji_archive_event AFTER INSERT ON ja_versions
          WHEN (SELECT mode FROM ji_control LIMIT 1)='SHADOW' AND (SELECT count(*) FROM ji_jobs)<16
          BEGIN INSERT OR IGNORE INTO ji_jobs SELECT NEW.id,'PENDING',0,MIN(retain_until,strftime('%s','now')+120) FROM ja_messages WHERE id=NEW.msg;END;
          CREATE TRIGGER IF NOT EXISTS ji_source_deleted AFTER DELETE ON ja_versions BEGIN
          DELETE FROM ji_jobs WHERE source=OLD.id;
          DELETE FROM state WHERE k IN (SELECT key FROM ji_evidence WHERE source=OLD.id)
            OR k IN (SELECT key FROM ji_results WHERE source=OLD.id);
          DELETE FROM ji_evidence WHERE source=OLD.id;
          DELETE FROM ji_results WHERE source=OLD.id;END;
          CREATE TRIGGER IF NOT EXISTS ji_cache_removed AFTER DELETE ON state BEGIN
            DELETE FROM ji_results WHERE key=OLD.k;DELETE FROM ji_evidence WHERE key=OLD.k;END;
          CREATE TRIGGER IF NOT EXISTS ji_context_edited AFTER UPDATE OF latest ON ja_messages
          WHEN OLD.latest IS NOT NEW.latest BEGIN
            DELETE FROM state WHERE k IN (SELECT key FROM ji_evidence WHERE source=OLD.latest);END;
          CREATE TRIGGER IF NOT EXISTS ji_context_changed AFTER UPDATE OF data,availability ON ja_versions BEGIN
            DELETE FROM state WHERE k IN (SELECT key FROM ji_evidence WHERE source=NEW.id);END;
          CREATE TRIGGER IF NOT EXISTS ji_latest_changed AFTER UPDATE OF latest ON ja_messages
          WHEN NEW.latest IS NOT NULL AND (SELECT mode FROM ji_control LIMIT 1)='SHADOW' AND (SELECT count(*) FROM ji_jobs)<16
          BEGIN INSERT OR IGNORE INTO ji_jobs VALUES(NEW.latest,'PENDING',0,MIN(NEW.retain_until,strftime('%s','now')+120));END;
          CREATE TRIGGER IF NOT EXISTS ji_message_created AFTER INSERT ON ja_messages
          WHEN NEW.latest IS NOT NULL AND (SELECT mode FROM ji_control LIMIT 1)='SHADOW' AND (SELECT count(*) FROM ji_jobs)<16
          BEGIN INSERT OR IGNORE INTO ji_jobs VALUES(NEW.latest,'PENDING',0,MIN(NEW.retain_until,strftime('%s','now')+120));END;''')
        with store.db:
            store.db.execute('DELETE FROM ji_control');store.db.execute('INSERT INTO ji_control VALUES (?)',(mode,))
        for event in ('INSERT','UPDATE'):
            store.db.executescript(f'''DROP TRIGGER IF EXISTS ji_transcript_{event.lower()};
              CREATE TRIGGER ji_transcript_{event.lower()} AFTER {event} ON js_transcripts BEGIN
              DELETE FROM state WHERE k IN (SELECT key FROM ji_evidence WHERE source=NEW.version);
              INSERT OR IGNORE INTO ji_jobs SELECT NEW.version,'PENDING',0,MIN(m.retain_until,strftime('%s','now')+120)
                FROM ja_versions v JOIN ja_messages m ON m.id=v.msg WHERE v.id=NEW.version
                AND (SELECT mode FROM ji_control LIMIT 1)='SHADOW' AND (SELECT count(*) FROM ji_jobs)<16;END;''')

    def stats(self):
        now=time.time()
        with self.store.db:self.store.db.execute('DELETE FROM ji_jobs WHERE expires<=?',(now,))
        count,oldest=self.store.db.execute('SELECT count(*),MIN(expires-120) FROM ji_jobs').fetchone()
        return {'count':count,'oldest_age_upper_bound':max(0,now-oldest) if oldest else 0}

    def claim(self):
        now=time.time()
        with self.store.db:
            self.store.db.execute('DELETE FROM ji_jobs WHERE expires<=?',(now,))
            self.store.db.execute("UPDATE ji_jobs SET state='PENDING' WHERE state='RUNNING' AND due<=?",(now,))
            row=self.store.db.execute("SELECT source FROM ji_jobs WHERE state='PENDING' AND due<=? ORDER BY source LIMIT 1",(now,)).fetchone()
            if not row:return None
            self.store.db.execute("UPDATE ji_jobs SET state='RUNNING',due=? WHERE source=?",(now+20,row[0]))
        snapshot=self.builder.build(row[0],now)
        if not snapshot:
            with self.store.db:self.store.db.execute('DELETE FROM ji_jobs WHERE source=?',(row[0],))
        return snapshot

    def finish(self,snapshot,proposal,reason):
        valid=self.builder.valid(snapshot)
        with self.store.db:
            if proposal is not None and valid:
                owner=snapshot['owner'];source=snapshot['source'];expires=min(snapshot['expires'],time.time()+3600)
                key=('ji_shadow',owner,source)
                self.store.put(dict(proposal=proposal,reason=reason,mode='SHADOW'),'ji_shadow',owner,source,expires_at=int(expires))
                self.store.archive.track_cache(key,owner,snapshot['chat'])
                self.store.db.execute('INSERT OR REPLACE INTO ji_results VALUES (?,?)',(source,self.store.index(key)))
                self.store.db.executemany('INSERT OR IGNORE INTO ji_evidence VALUES (?,?)',
                    [(version,self.store.index(key)) for version,digest in snapshot['references'].values()])
            self.store.db.execute('DELETE FROM ji_jobs WHERE source=?',(snapshot['source'],))
            self.store.db.execute('DELETE FROM ji_results WHERE NOT EXISTS(SELECT 1 FROM state WHERE k=ji_results.key)')
        return valid
