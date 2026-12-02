"""Одна справедливая CPU-полоса поиска; SQLite остаётся в потоках профилей."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import functools
import time

from search_model import default_encoder,ModelUnavailable


class SearchRuntime:
    def __init__(self,runtime):
        self.r=runtime
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='journal-search')
        self.active=None
        self.compute_future=None
        self.position=0
        self.after={}
        self.model_after=0
        self.state='MODEL_UNAVAILABLE'
        self.batches=0
        self.failures=0

    def schedule_many(self,owners):
        if self.active is not None and not self.active.done() or self.r.stopping.is_set():return
        now=time.time()
        if now<self.model_after or not owners:return
        encoder=default_encoder()
        if not all((encoder.folder/name).is_file() for name in ('model.onnx','tokenizer.json')):
            self.state='MODEL_UNAVAILABLE';self.model_after=now+5;return
        for offset in range(len(owners)):
            position=(self.position+offset)%len(owners);owner=owners[position]
            if now<self.after.get(owner,0):continue
            self.position=(position+1)%len(owners)
            self.active=self.r.spawn(self.process(owner))
            return

    async def process(self,owner):
        work=[]
        try:
            async with self.r.owner_locks[owner]:
                work=await self.r.work(owner,lambda a:a.store.search.index.claim())
            if not work:
                self.after[owner]=time.time()+1
                return
            self.state='BUILDING'
            encoder=default_encoder()
            loop=asyncio.get_running_loop()
            import numpy as np
            for source in work:
                vectors=[]
                # Отпускаем модель после каждого малого batch: интерактивный
                # запрос не ждёт завершения всей исходной записи или профиля.
                for start in range(0,len(source['chunks']),4):
                    part=source['chunks'][start:start+4]
                    self.compute_future=self.pool.submit(functools.partial(encoder.encode,part,batch_size=4))
                    values=await asyncio.shield(asyncio.wrap_future(self.compute_future))
                    vectors.append(values)
                    await asyncio.sleep(0)
                async with self.r.owner_locks[owner]:
                    await self.r.work(owner,lambda a,s=source,v=np.concatenate(vectors):a.store.search.index.complete(s,v))
            self.batches+=1
            self.state='READY'
            self.after[owner]=time.time()+.02
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.failures+=1
            reason=str(exc) if isinstance(exc,ModelUnavailable) else 'INDEX_'+type(exc).__name__.upper()
            self.state='MODEL_UNAVAILABLE' if isinstance(exc,ModelUnavailable) else 'DEGRADED'
            self.model_after=time.time()+min(300,15*2**min(self.failures,4))
            self.after[owner]=self.model_after
            for source in work:
                try:
                    async with self.r.owner_locks[owner]:
                        def failed(account,s=source):
                            index=account.store.search.index
                            with account.store.db:
                                if index.db.execute('SELECT 1 FROM js_jobs WHERE version=?',(s['version'],)).fetchone():
                                    index.fail(s['version'],reason)
                        await self.r.work(owner,failed)
                except Exception:
                    pass  # Истёкшая lease восстанавливается ограниченным числом попыток.

    def snapshot(self):
        return dict(state=self.state,active=int(bool(self.active and not self.active.done())),batches=self.batches,failures=self.failures)

    async def close(self):
        if self.active and not self.active.done():await self.active
        if self.compute_future and not self.compute_future.done():self.r.requires_hard_exit=True
        self.pool.shutdown(wait=False,cancel_futures=True)
