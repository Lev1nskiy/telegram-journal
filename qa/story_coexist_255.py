"""Изолированное совместное выполнение обработчика и Journal, без сети."""
import asyncio, json, os, sys, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
if os.name=="nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()
from qa.story_matrix_255 import case, metrics
from qa.test_native_access import NativeRuntimeTest, event
from qa.test_concurrency import direct


async def run():
    report={}
    async def workload(runtime, api, ingest):
        await ingest([direct(101,11,"/start"),direct(102,33,"/start")])
        stress=asyncio.create_task(case(500,50))
        turns=[]
        for i in range(10):
            start=time.perf_counter()
            await ingest([event(200+2*i,11,100+i,text="контроль архива "+str(i)),
                          direct(201+2*i,33,"/tasks")])
            turns.append(time.perf_counter()-start)
            if stress.done():
                break
        report.update(story=await stress, journal_batches=len(turns),
                      handler_errors=runtime.metrics.counts["handler_errors"],inbox_sec=metrics(turns))
        assert not report["handler_errors"]
        assert await runtime.work(11,lambda a:a.store.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0])>=len(turns)
    await NativeRuntimeTest().run_case(workload)
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    asyncio.run(run())
