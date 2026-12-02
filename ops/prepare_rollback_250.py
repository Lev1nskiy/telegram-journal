"""Откат к 2.4.8: отменить производные работы, сохранить исходные данные/ledger."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.migrate_2452 import databases


def prepare(app):
    import bot_22_experimental as bot
    profiles=cancelled=0
    for path,ident in databases(Path(app)):
        key=Path.home()/'.telegram-journal-keys'/(ident+'.key')
        if key.is_symlink() or not key.is_file():raise ValueError('Original profile key required')
        account=bot.open_profile(path,key.read_bytes())
        try:
            store=account.store;profiles+=1;owner=store.get('owner')
            with store.db:
                cancelled+=store.db.execute('SELECT count(*) FROM js_jobs').fetchone()[0]
                store.db.execute('DELETE FROM js_jobs')
                store.db.execute('DELETE FROM js_documents')
                # Триггер удаления остаётся: старый код тоже удаляет транскрипции
                # и производные записи при expiry/revoke исходного архива.
                for name in ('js_source_insert','js_source_change','js_transcript_insert','js_transcript_change'):
                    store.db.execute('DROP TRIGGER IF EXISTS '+name)
                for job,blob in store.db.execute('SELECT id,job FROM queue').fetchall():
                    method,payload=store.unpack(blob)
                    if 'references' in (payload.get('_journal_ui') or {}):
                        store.db.execute('DELETE FROM queue WHERE id=?',(job,))
                token=store.get('ds_active',owner)
                if token:store.forget('ds_session',owner,token)
                store.forget('ds_input',owner);store.forget('ds_active',owner)
                store.put(True,'js_rebuild_requested')
                # Не отменяем Broadcast V2: обе версии поддерживают тот же протокол.
                # js_transcripts, ja_*, jm_*, jv_*, jb_* и исходные ключи сохраняются.
        finally:account.close()
    return profiles,cancelled


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--app',type=Path,required=True)
    args=parser.parse_args();print('2.5.0 rollback prepared:',prepare(args.app))
