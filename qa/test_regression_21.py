import os
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
from cryptography.fernet import Fernet
import bot_22_experimental as bot

with tempfile.TemporaryDirectory() as folder:
    dbpath = Path(folder)/'archive.db'
    key=Fernet.generate_key()
    owner=11
    peer={'id':22,'type':'private','first_name':'Тест'}
    conn={'id':'connected','user':{'id':owner},'is_enabled':True}
    db=sqlite3.connect(dbpath)
    store=bot.Store(db,key)
    for k in ('owner',):
        store.put(owner,k)
    store.put(True,'conn','connected')
    store.put({'body':'старое','sender':'Тест'},'msg',22,7)
    store.put({'skip':True},'msg',22,8)
    store.put([321,123.0],'cursor')
    store.forget('quiet_queue_migrated')
    store.say(owner, '📨 Входящее · Тест · №100\n' + 'э'*4000)
    store.send('sendPhoto', chat_id=owner, photo='preview-only')
    store.say(owner, '⏳ Автоудаление · Тест · №105\nФото')
    store.send('sendPhoto', chat_id=owner, photo='timer-preview')
    store.say(owner, '✏️ Изменено · Тест · №100\nБыло и стало')
    store.send('sendPhoto', chat_id=owner, photo='keep-edit')
    store.say(owner, '🗑 Удалено · Тест · №100\nКопия')
    store.send('sendPhoto', chat_id=owner, photo='keep-delete')
    db.commit()
    # Actual legacy two-column schema, with encrypted legacy rows.
    db.execute('ALTER TABLE state RENAME TO newstate')
    db.execute('CREATE TABLE state(k BLOB PRIMARY KEY,v BLOB NOT NULL)')
    db.execute('INSERT INTO state(k,v) SELECT k,v FROM newstate')
    db.execute('DROP TABLE newstate')
    db.commit()
    db.close()
    clock=1_000_000_000
    def reload_db():
        db=sqlite3.connect(dbpath)
        return db,bot.Store(db,key)
    with patch.object(bot.time, 'time', return_value=clock):
        db,store=reload_db()
        def nowhere(method,**kwargs):
            if method=='getBusinessConnection': return {'user':{'id':99},'is_enabled':True}
            raise AssertionError(method)
        def handle(kind,payload):
            with db: bot.handle(store,{kind:payload},'test-pair',nowhere)
        def event(kind='business_message',mid=1, **fields):
            record={'chat':peer,'from':peer,'business_connection_id':'connected','message_id':mid,'date':clock}
            record.update(fields)
            handle(kind,record)
        def remove(*ids):
            handle('deleted_business_messages',{'chat':peer,'business_connection_id':'connected','message_ids':ids})
        def drain():
            got=[]
            while store.deliver(lambda method,**p: got.append((method,p))): pass
            assert all(p['chat_id']==owner for _,p in got)
            return got
        def bodies(data):
            return [p.get('text','') for _,p in data]
        def cmd(text,uid=owner):
            p={'id':uid,'type':'private'}
            handle('message',{'chat':p,'from':p,'text':text})
        assert store.get('owner')==owner and store.get('cursor')==[321,123.0]
        migrated=drain()
        assert [p['photo'] for m,p in migrated if m=='sendPhoto']==['keep-edit','keep-delete']
        assert len(migrated)==4 and bodies(migrated)[0].startswith('✏️') and bodies(migrated)[2].startswith('🗑')
        cmd('/version',99)
        assert not drain()
        cmd('/version')
        assert ('Журнал ' + bot.VERSION) in bodies(drain())[0]
        remove(7,8)
        assert len(log:=drain())==1 and 'старое' in bodies(log)[0]
        event(text='один')
        event(mid=2,photo=[{'file_id':'A','width':1,'height':1}])
        assert drain()==[]
        db.close(); db,store=reload_db()
        event('edited_business_message',text='два')
        assert '<blockquote>один</blockquote>' in (notice := bodies(drain())[0])
        assert '<blockquote>два</blockquote>' in notice
        event('edited_business_message',mid=2,photo=[{'file_id':'B','width':1,'height':1}])
        assert [p['photo'] for m,p in drain() if m=='sendPhoto']==['A','B']
        remove(1,2)
        log=drain()
        assert 'два' in bodies(log)[0] and log[-1][1]['photo']=='B'
        # Owner-originating service update, persistent timer, known/unknown chat isolation.
        event(mid=3,message_auto_delete_timer_changed={'message_auto_delete_time':86400},**{'from':{'id':owner}})
        db.close(); db,store=reload_db()
        event(mid=4,text='таймер')
        assert not drain()
        event(mid=5,photo=[{'file_id':'T','width':2,'height':2}])
        assert not drain()
        remove(4,5)
        timed = drain()
        assert 'таймер' in bodies(timed)[0] and timed[-1][1]['photo']=='T'
        event(mid=6,text='второй чат',chat={'id':33,'type':'private'},**{'from':{'id':33}})
        event(mid=7,text='исходящее',**{'from':{'id':owner}})
        event(mid=8,text='чужой аккаунт',business_connection_id='other')
        assert drain()==[]
        event(mid=9,message_auto_delete_timer_changed={'message_auto_delete_time':0})
        event(mid=10,text='без таймера')
        assert drain()==[]
        cmd('/timer 22 365',99)
        assert store.get('manual_timer',22) is None and not drain()
        cmd('/start bizChat22')
        start = bodies(drain())[0]
        assert 'Автоматизация чатов' in start and '/timer 22 7' not in start
        assert 'диалога 22' in start
        cmd('/timer 22 365')
        drain()
        event(mid=11,text='год')
        assert not drain()
        cmd('/timer 22 0')
        drain()
        event(mid=12,text='без таймера')
        assert not drain()
        event(mid=13,photo=[])
        remove(13)
        assert len(log:=drain())==1 and 'недоступно' in bodies(log)[0]
        event(mid=14,photo=[{'file_id':'private'}],has_protected_content=True)
        remove(14)
        assert len(log:=drain())==1 and 'Защищённое' in bodies(log)[0]
        with patch.object(bot.time, 'time', return_value=clock+bot.CACHE_SECONDS+1):
            assert store.get('msg',22,10) is None
            store.purge_expired()
            remove(10,11)
            texts=bodies(drain())
            assert 'Копии нет' in texts[0] and 'год' in texts[1]
            assert store.get('owner')==owner and store.get('conn','connected')
        print('OK — silent text and media, old/new edits, deletion, TTL on/off, restart, manual timer, longer timers, inaccessible/protected media, owner isolation, cache expiry, legacy migration.')
