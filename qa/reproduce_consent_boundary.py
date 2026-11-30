"""Run the delayed-consent scenario against an explicitly selected source tree."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch
from cryptography.fernet import Fernet

parser=argparse.ArgumentParser();parser.add_argument('--source',type=Path,required=True);args=parser.parse_args()
sys.path.insert(0,str(args.source.resolve()))
import bot_22_experimental as bot
with patch('time.time',return_value=1000),sqlite3.connect(':memory:') as db:
    store=bot.Store(db,Fernet.generate_key());a=bot.DialogArchive(store,bot.MEDIA,bot.notification,bot.format_time)
    with db:
        store.put(11,'owner');store.put(True,'conn','synthetic')
        a.command(11,'/archive_offer 22 7');code=store.get('ja_offer',11,22)['code']
        def message(mid,date,text):
            bot.handle(store,{'business_message':{'business_connection_id':'synthetic','chat':{'type':'private','id':22},
                        'from':{'id':22},'message_id':mid,'date':date,'text':text}},None,None,received_at=1000)
        message(10,900,'/archive_consent '+code)
        message(11,901,'synthetic after consent')
    print(json.dumps(dict(version=bot.VERSION,confirmation_sent=900,processed_at=1000,
                         policy_since=a.policy(11,22)['since'],after_sent=901,
                         archived=db.execute('SELECT count(*) FROM ja_messages').fetchone()[0])))
