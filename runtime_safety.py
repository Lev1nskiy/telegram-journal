"""Короткие невложенные locks и ограниченная диагностика без личных идентификаторов."""
import asyncio
from collections import defaultdict
import contextvars
import time

operation_category=contextvars.ContextVar('journal_operation',default='profile_transaction')
admin_event=contextvars.ContextVar('journal_admin_event',default=None)
ingress_deadline=contextvars.ContextVar('journal_ingress_deadline',default=None)


class WorkTimeout(RuntimeError):pass
class LockContractError(RuntimeError):pass


class ProfileLock:
    def __init__(self,metrics,wait_budget=8):
        self.lock=asyncio.Lock();self.metrics=metrics;self.wait_budget=wait_budget
        self.holder=None;self.since=0.;self.waiters=0;self.category=None
    async def __aenter__(self):
        if self.holder is asyncio.current_task():
            self.metrics.count('lock_contract_errors');raise LockContractError('LOCK_REENTRY')
        start=time.monotonic();self.waiters+=1
        try:
            async with asyncio.timeout(self.wait_budget):await self.lock.acquire()
        except TimeoutError:
            self.metrics.count('lock_wait_exceeded');raise WorkTimeout('LOCK_WAIT_EXCEEDED') from None
        finally:
            self.waiters-=1;self.metrics.sample('lock_wait_seconds',time.monotonic()-start)
        self.holder=asyncio.current_task();self.since=time.monotonic();self.category=operation_category.get()
        return self
    async def __aexit__(self,*args):
        self.metrics.sample('lock_hold_seconds',time.monotonic()-self.since)
        self.holder=None;self.since=0.;self.category=None;self.lock.release()
    def locked(self):return self.lock.locked()


def lock_snapshot(locks):
    now=time.monotonic();values=list(locks.values());categories=defaultdict(int)
    for lock in values:
        if lock.locked():categories[lock.category or 'profile_transaction']+=1
    return dict(held=sum(v.locked() for v in values),waiters=sum(v.waiters for v in values),
        longest_hold_seconds=max((now-v.since for v in values if v.locked()),default=0),
        long_holds=sum(v.locked() and now-v.since>2 for v in values),categories=dict(categories))


class SearchQueryDeferred(RuntimeError):
    def __init__(self,state):
        import copy
        self.state=copy.deepcopy(state)
        super().__init__('SEARCH_COMPUTATION_DEFERRED')
