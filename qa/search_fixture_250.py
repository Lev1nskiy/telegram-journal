"""Исключительно синтетический encoder для lifecycle-тестов, не для QA качества."""
import hashlib
import sqlite3
import time
from cryptography.fernet import Fernet
import numpy as np
import bot_22_experimental as bot
from search_index import SearchIndexManager


class FixtureEncoder:
    model_id='synthetic-lifecycle-only-v1'
    dimension=8
    spec={'id':'synthetic-lifecycle-only','threshold':.7,'semantic_rrf_weight':.7}
    def encode(self,texts,*,query=False,batch_size=8):
        result=[]
        for text in texts:
            vector=np.zeros(self.dimension,dtype=np.float32)
            for word in text.lower().split():
                number=int.from_bytes(hashlib.sha256(word.encode()).digest()[:2],'little')%self.dimension
                vector[number]+=1
            vector/=max(float(np.linalg.norm(vector)),1e-12)
            result.append(vector)
        return np.array(result,dtype=np.float32)


def profile(path=':memory:',owner=11,encoder=None,key=None):
    db=sqlite3.connect(path)
    store=bot.Store(db,key or Fernet.generate_key())
    archive=bot.DialogArchive(store,bot.MEDIA,bot.notification,bot.format_time)
    with db:
        store.put(owner,'owner');store.put(True,'conn','fixture')
        store.put({'mode':'active','cid':'fixture','since':0,'days':30},'ja_policy',owner,22)
    index=SearchIndexManager(store,encoder or FixtureEncoder())
    return store,index


def message(store,mid=1,text='синтетическое сообщение',chat=22,now=None,kind='business_message',**fields):
    now=int(time.time()) if now is None else int(now)
    owner=store.get('owner')
    value=dict(business_connection_id='fixture',chat={'id':chat,'type':'private'},
               message_id=mid,date=now,**{'from':{'id':chat,'first_name':'Synthetic'}})
    if text is not None:value['text']=text
    value.update(fields)
    with store.db:
        store.archive.capture(owner,store.archive.scope(owner,chat),kind,value,store.archive.policy(owner,chat),now)
    return value


def drain(index):
    for _ in range(10000):
        work=index.claim()
        if not work:
            if not index.db.execute("SELECT 1 FROM js_jobs WHERE state IN ('PENDING','RETRY')").fetchone():
                return
        for source in work:
            vectors=index.encoder.encode(source['chunks'])
            assert index.complete(source,vectors)
    raise AssertionError('Fixture queue did not drain')
