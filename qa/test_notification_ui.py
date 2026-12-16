"""Native UI contract and real encrypted SQLite integration; no Telegram client Live QA."""
import json
import time
import unittest
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from qa import test_intelligent_memory as fixture
from journal_diff import atoms, compare, entities, markup, paginate, units
from journal_renderer import edit_card, deletion_card, task_manager, content_entities
import bot_22_experimental as bot


class Parser(HTMLParser):
    def __init__(self): super().__init__(); self.stack=[];self.text=''
    def handle_starttag(self,tag,attrs):self.stack.append(tag)
    def handle_endtag(self,tag):
        if not self.stack or self.stack.pop()!=tag:raise AssertionError('Crossing HTML tags')
    def handle_data(self,data):self.text+=data


def validate(text):
    p=Parser();p.feed(text);assert not p.stack;assert units(p.text)<=4096;return p.text


class DiffTest(unittest.TestCase):
    def test_reconstructs_source_and_target_without_changing_unchanged_atoms(self):
        for before,after in [('Привет','Привет!'),('срок 12:30','срок 15:30'),('а\nб','а\nновый б'),('Хлеб и сыр','Только хлеб'),('','Текст'),('Удалить',''),('да да да','да да'),('документ.pdf','документ.zip')]:
            with self.subTest(before=before,after=after):
                old,new,inline,n=compare(before,after)
                self.assertEqual(''.join(v.text for v in old),before)
                self.assertEqual(''.join(v.text for v in new),after)
                self.assertEqual(''.join(v.text for v in inline if v.change!='insert'),before)
                self.assertEqual(''.join(v.text for v in inline if v.change!='delete'),after)
                self.assertEqual(n>0,before!=after)
                validate(markup(inline))
    def test_grapheme_clusters_and_utf16_entities(self):
        text='👩🏽‍💻 е\u0308 🇷🇺';self.assertEqual(len(atoms(text)),5)
        old,new,inline,n=compare('👩🏽‍💻 е\u0308','👩🏽‍💻 ё')
        self.assertFalse(any(v.change for v in inline if '👩' in v.text))
        source=[{'type':'bold','offset':units('👩🏽‍💻 '),'length':2}]
        self.assertIn('<b>е\u0308</b>',markup(atoms(text,source)))
        self.assertEqual(entities([{'type':'bold','offset':1,'length':1}],'😀'),[])
    def test_format_only_changes_are_compared(self):
        old,new,inline,count=compare('Отчёт','Отчёт',[],[{'type':'bold','offset':0,'length':5}])
        self.assertGreater(count,0);self.assertTrue(any(v.change=='insert' for v in inline));validate(markup(inline))
    def test_escape_links_and_untrusted_entity_payload(self):
        value='<script> & "'
        self.assertNotIn('<script>',markup(atoms(value)))
        invalid=[{'type':'text_link','offset':0,'length':4,'url':'javascript:alert(1)'},{'type':'text_mention','offset':0,'length':4,'user':{'id':123}}]
        self.assertEqual(entities(invalid,'test'),[])
        valid=[{'type':'text_link','offset':0,'length':4,'url':'https://example.org/?a="&b=1'}]
        self.assertIn('&quot;',markup(atoms('test',valid)))
    def test_code_pre_and_diff_do_not_generate_invalid_nesting(self):
        _,_,inline,_=compare('aaa','aab',[{'type':'code','offset':0,'length':3}],[{'type':'code','offset':0,'length':3}])
        html=markup(inline);validate(html);self.assertNotIn('<code><s>',html)
    def test_long_pagination_preserves_all_content(self):
        value=('👩🏽‍💻 < &\nе\u0308 '*700)
        parts=paginate(atoms(value));self.assertGreater(len(parts),1)
        self.assertEqual(''.join(v.text for p in parts for v in p),value)
        for p in parts:self.assertLessEqual(units(''.join(v.text for v in p)),1100);validate(markup(p))
    def test_pathological_combining_cluster_is_explicitly_paginated(self):
        value='a'+'\u0301'*6000;parts=paginate(atoms(value))
        self.assertGreater(len(parts),1);self.assertEqual(''.join(v.text for p in parts for v in p),value)
    def test_three_modes_highlights_and_default(self):
        old={'message_text':'Встреча в 12:00','sent_at':100,'sender_name':'Тест','text_entities':[]}
        new=dict(old,message_text='Встреча в 15:00',edited_at=200,sender_username='synthetic')
        detailed=edit_card(old,new);self.assertIn('Было',detailed.text);self.assertIn('Стало',detailed.text)
        self.assertNotIn('<s>',detailed.text);self.assertNotIn('<u>',detailed.text)
        inline=edit_card(old,new,mode='inline');self.assertEqual(inline.text.count('Встреча'),2)
        compact=edit_card(old,new,mode='compact');self.assertIn('Встреча в 12:00',compact.text);self.assertIn('Встреча в 15:00',compact.text)
        for card in (detailed,inline,compact):validate(card.text)
    def test_missing_original_and_deletion_observed_are_honest(self):
        card=edit_card(None,{'message_text':'новое','sent_at':100,'edited_at':200})
        self.assertIn('Предыдущая версия недоступна',card.text)
        deletion=deletion_card(None,200);self.assertIn('зарегистрировано',deletion.text);self.assertIn('неизвестно',deletion.text)
    def test_media_caption_entity_offsets(self):
        item={'message_text':'Текст','text_entities':[{'type':'bold','offset':0,'length':5}]}
        value='Фотография\nТекст';self.assertIn('<b>Текст</b>',markup(atoms(value,content_entities(item,value))))


class UIIntegrationTest(unittest.TestCase):
    def fixture(self):
        f=fixture.MemoryTest('test_revoke_removes_tasks_and_queued_content');f.setUp();self.addCleanup(f.doCleanups);return f
    def query(self,f,data,owner=11,mid=900):
        with f.store.db:
            bot.handle(f.store,{'callback_query':{'id':'synthetic-'+str(time.monotonic_ns()),'from':{'id':owner},
                'message':{'chat':{'id':11,'type':'private'},'message_id':mid},'data':data}},None,None)
    def key(self,f,label):
        for method,payload in reversed(f.jobs()):
            for row in payload.get('reply_markup',{}).get('inline_keyboard',[]):
                for item in row:
                    if label in item['text']:return item['callback_data']
        self.fail('Button missing: '+label)
    def test_edit_card_one_message_no_internal_ids_and_source_times(self):
        f=self.fixture();f.send('Нейтральный текст',mid=1);f.clear();f.now+=5
        f.send('Нейтральный текст!',kind='edited_business_message',mid=1,edit_date=f.now,date=f.now-5)
        jobs=f.jobs();self.assertEqual(len(jobs),1);p=jobs[0][1]
        self.assertIn('Было',p['text']);self.assertNotIn('№',p['text']);self.assertNotIn('message_id',p['text'])
        validate(p['text']);data=self.key(f,'Свернуть');f.clear();self.query(f,data)
        self.assertEqual([m for m,p in f.jobs()],['editMessageText','answerCallbackQuery'])
        self.assertNotIn('Было',f.jobs()[0][1]['text']);self.assertEqual(f.store.ui.mode(11),'detailed')
    def test_modes_history_and_full_content_are_paged(self):
        f=self.fixture();f.send('А'*3500,mid=1);f.clear();f.now+=1
        f.send('Б'*3500,mid=1,kind='edited_business_message',edit_date=f.now,date=f.now-1)
        self.assertIn('часть 1/',f.jobs()[0][1]['text']);history=self.key(f,'История');f.clear();self.query(f,history)
        self.assertIn('Версия 2/2',f.jobs()[0][1]['text']);validate(f.jobs()[0][1]['text'])
        previous=self.key(f,'‹ Версия');f.clear();self.query(f,previous)
        self.assertIn('Версия 1/2',f.jobs()[0][1]['text']);self.assertIn('А',f.jobs()[0][1]['text'])
    def test_settings_persist_restart_and_are_profile_isolated(self):
        f=self.fixture();f.command('/settings');data=self.key(f,'Компактно');f.clear();self.query(f,data)
        self.assertEqual(f.store.ui.mode(11),'compact');self.assertEqual(f.store.ui.mode(22),'detailed')
        f.account.close();f.open();self.assertEqual(f.store.ui.mode(11),'compact')
        f.send('Ровный текст',mid=1);f.clear();f.send('Другой текст',mid=1,kind='edited_business_message',edit_date=f.now+1)
        self.assertIn('Было',f.jobs()[0][1]['text'])
    def test_owner_forgery_stale_double_click_and_message_binding(self):
        f=self.fixture();f.command('/settings');data=self.key(f,'Компактно');f.clear();self.query(f,data,owner=22)
        self.assertEqual(f.jobs(),[]);self.assertEqual(f.store.ui.mode(11),'detailed')
        self.query(f,data);f.clear();self.query(f,data)
        self.assertEqual([m for m,p in f.jobs()],['answerCallbackQuery']);self.assertIn('устарела',f.jobs()[0][1]['text'])
        f.clear();f.command('/settings');data=self.key(f,'Встроенно');self.query(f,data,mid=901)
        newer=self.key(f,'Подробно');f.clear();self.query(f,newer,mid=902)
        self.assertEqual(f.store.ui.mode(11),'inline');self.assertEqual([m for m,p in f.jobs()],['answerCallbackQuery'])
    def test_revoke_purges_card_and_multi_dialog_task_queue(self):
        f=self.fixture();f.send('Купи молоко');f.send('Оплати счёт',chat=33,sender=33);f.clear();f.command('/tasks')
        data=self.key(f,'Подробнее');self.assertIn('Купи',repr(f.jobs()));f.command('/archive_delete 22')
        self.assertNotIn('Купи',repr(f.jobs()));f.clear();self.query(f,data)
        self.assertNotIn('Купи',repr(f.jobs()))
    def test_task_action_preserves_id_updates_counters_and_no_duplicate(self):
        f=self.fixture();f.send('Купи молоко');ident=f.tasks()[0]['id'];f.clear();f.command('/tasks')
        data=self.key(f,'Подробнее');f.clear();self.query(f,data);done=self.key(f,'Выполнено');f.clear();self.query(f,done)
        self.assertEqual(f.tasks()[0]['id'],ident);self.assertEqual(f.tasks()[0]['status'],'COMPLETED')
        self.assertIn('Активных: 0',f.jobs()[0][1]['text']);self.assertEqual([m for m,p in f.jobs()],['editMessageText','answerCallbackQuery'])
        f.clear();self.query(f,done);self.assertEqual(f.tasks()[0]['status'],'COMPLETED');self.assertEqual(len(f.jobs()),1)
    def test_snooze_changes_scheduler_once(self):
        f=self.fixture();f.send('Купи молоко');f.clear();f.command('/tasks');self.query(f,self.key(f,'Подробнее'))
        action=self.key(f,'Отложить');f.clear();self.query(f,action);due=f.tasks()[0]['due']
        self.assertEqual(due,f.now+3600);self.assertEqual(f.store.get('memory_pending',11)[0]['due'],due)
        self.query(f,action);self.assertEqual(f.tasks()[0]['due'],due)
    def test_edit_flow_edits_existing_card_and_preserves_task_identity(self):
        f=self.fixture();f.send('Купи молоко');ident=f.tasks()[0]['id'];f.clear();f.command('/tasks')
        self.query(f,self.key(f,'Подробнее'));self.query(f,self.key(f,'Изменить'));f.clear();f.command('Купи молоко и хлеб')
        self.assertEqual(f.tasks()[0]['body'],'Купи молоко и хлеб');self.assertEqual(f.tasks()[0]['id'],ident)
        self.assertEqual([m for m,p in f.jobs()],['editMessageText'])
    def test_due_input_without_prefix_preserves_body_and_scheduler(self):
        f=self.fixture();f.send('Купи молоко');body=f.tasks()[0]['body'];self.query(f,self.key(f,'Подробнее'));self.query(f,self.key(f,'Изменить срок'));f.clear()
        f.command('завтра в 17:00');self.assertEqual(f.tasks()[0]['body'],body);self.assertTrue(f.tasks()[0]['due'])
        self.assertEqual(f.store.get('memory_pending',11)[0]['due'],f.tasks()[0]['due'])
    def test_priority_and_category_are_explicit_user_fields(self):
        f=self.fixture();f.send('Купи молоко');f.command('/tasks');self.query(f,self.key(f,'Подробнее'));self.query(f,self.key(f,'Изменить'))
        f.command('приоритет: высокий');self.assertEqual(f.tasks()[0]['priority'],'high');self.assertIn('🔴',f.jobs()[-1][1]['text'])
        self.query(f,self.key(f,'Подробнее'));self.query(f,self.key(f,'Изменить'));f.command('категория: Быт')
        self.assertEqual(f.tasks()[0]['category'],'Быт');self.assertIn('Быт',f.jobs()[-1][1]['text'])
    def test_owner_can_correct_assignee_without_altering_the_task_or_due(self):
        f=self.fixture();f.send('Купи молоко завтра');before=f.tasks()[0];f.command('/tasks')
        self.query(f,self.key(f,'Подробнее'));self.query(f,self.key(f,'Изменить'))
        f.command('исполнитель: неизвестный')
        self.assertEqual(f.tasks()[0],before)
        f.clear();f.command('Исполнитель: собеседник');after=f.tasks()[0]
        self.assertEqual((after['id'],after['body'],after['due']),(before['id'],before['body'],before['due']))
        self.assertEqual((after['assignee'],after['feedback']),('peer','assignee_corrected_by_user'))
        self.assertEqual(after['revision'],before['revision']+1)
        self.assertEqual([method for method,_ in f.jobs()],['editMessageText'])
        self.query(f,self.key(f,'Подробнее'));self.assertIn('Исполнитель: собеседник',f.jobs()[-2][1]['text'])
    def test_explicit_feedback_cannot_be_replayed_or_submitted_by_a_peer(self):
        f=self.fixture();f.send('Купи молоко');f.command('/tasks')
        self.query(f,self.key(f,'Подробнее'));correct=self.key(f,'Верно')
        self.query(f,correct,owner=22);self.assertIsNone(f.tasks()[0].get('feedback'))
        self.query(f,correct)
        self.assertEqual(f.tasks()[0]['feedback'],'correct_by_user')
        self.query(f,self.key(f,'Подробнее'));wrong=self.key(f,'Это не задача')
        self.query(f,wrong);self.query(f,wrong)
        self.assertEqual(f.tasks(),[])
        self.assertEqual(f.store.get('memory_false_positives',11),1)
        self.assertIn('deleted_false_positive',f.store.memory.diagnostics(11))
    def test_queued_ui_metadata_removed_in_async_build_and_invalid_after_disconnect(self):
        from journal_runtime import Runtime, Metrics
        from types import SimpleNamespace
        f=self.fixture();f.send('Купи молоко');f.clear();f.command('/tasks')
        job,blob=f.store.db.execute('SELECT id,job FROM queue').fetchone();method,payload=f.store.unpack(blob)
        runtime=object.__new__(Runtime);runtime.metrics=Metrics();item=(job,blob,0,f.now,method,payload,False)
        built=runtime.build(f.account,item);self.assertNotIn('_journal_ui',built[1])
        f.store.put(False,'conn','abc');self.assertIsNone(runtime.build(f.account,item));self.assertFalse(runtime.valid(f.account,item))
    def test_legacy_plain_revision_fingerprint_is_not_changed_by_new_entity_metadata(self):
        f=self.fixture();f.send('Обычный текст',mid=1);count=f.store.db.execute('SELECT count(*) FROM ja_versions').fetchone()[0]
        # Existing encrypted version with no entities field has the same legacy identity.
        row=f.store.db.execute('SELECT id,data FROM ja_versions').fetchone();data=f.store.unpack(row[1]);data.pop('text_entities',None)
        f.store.db.execute('UPDATE ja_versions SET data=? WHERE id=?',(f.store.pack(data),row[0]));f.clear()
        f.send('Обычный текст',mid=1);self.assertEqual(f.store.db.execute('SELECT count(*) FROM ja_versions').fetchone()[0],count)
        self.assertEqual(f.jobs(),[])
    def test_direct_task_notification_actions_edit_existing_notification(self):
        f=self.fixture();f.send('Купи молоко');done=self.key(f,'Выполнено');f.clear();self.query(f,done)
        self.assertEqual(f.tasks()[0]['status'],'COMPLETED');self.assertIn('Задача выполнена',f.jobs()[0][1]['text'])
    def test_deletion_pagination_observed_and_unknown_source(self):
        f=self.fixture();f.send('Текст',mid=1);f.clear();f.now+=5
        f.send('',kind='deleted_business_messages',message_ids=[1],mid=2)
        self.assertIn('Удаление зарегистрировано',f.jobs()[0][1]['text']);self.assertIn('Отправлено',f.jobs()[0][1]['text'])
        self.assertNotIn('№',f.jobs()[0][1]['text'])
    def test_caption_formatting_only_edit_and_replay_dedup(self):
        f=self.fixture();f.send(None,mid=1,photo=[{'file_id':'synthetic','file_unique_id':'synthetic'}],caption='Подпись')
        f.clear();payload=dict(photo=[{'file_id':'synthetic','file_unique_id':'synthetic'}],caption='Подпись',caption_entities=[{'type':'bold','offset':0,'length':7}],edit_date=f.now+1)
        f.send(None,mid=1,kind='edited_business_message',**payload);self.assertIn('<b>Подпись</b>',f.jobs()[0][1]['text']);self.assertNotIn('<u>',f.jobs()[0][1]['text'])
        f.clear();f.send(None,mid=1,kind='edited_business_message',**payload);self.assertEqual(f.jobs(),[])
    def test_retention_and_restricted_history_fail_closed(self):
        f=self.fixture();f.send('Текст',mid=1);f.clear();f.send('Правка',mid=1,kind='edited_business_message',edit_date=f.now+1)
        data=self.key(f,'История');f.now+=86401;f.clear();self.query(f,data)
        self.assertEqual([m for m,p in f.jobs()],['answerCallbackQuery']);self.assertNotIn('Правка',repr(f.jobs()))
    def test_queue_ui_metadata_removed_and_access_rechecked_at_send(self):
        f=self.fixture();f.send('Купи молоко');f.clear();f.command('/tasks');sent=[]
        f.store.deliver(lambda method,**params:sent.append((method,params)))
        self.assertEqual(len(sent),1);self.assertNotIn('_journal_ui',sent[0][1])
        f.command('/tasks');f.store.put(False,'conn','abc');sent.clear();f.store.deliver(lambda m,**p:sent.append((m,p)))
        self.assertEqual(sent,[])
    def test_stale_edit_api_400_never_generates_a_new_error_message(self):
        f=self.fixture();f.command('/settings');self.query(f,self.key(f,'Компактно'));f.clear()
        f.store.send('editMessageText',chat_id=11,message_id=900,text='x')
        sent=[]
        def call(method,**params):sent.append(method);raise bot.ApiError(400)
        f.store.deliver(call);self.assertEqual(sent,['editMessageText'])
    def test_navigation_search_reuses_existing_engine_and_edits_card(self):
        f=self.fixture();f.send('Синтетический отчёт',mid=1);f.clear();f.command('/tasks')
        self.query(f,self.key(f,'Поиск'));f.clear();f.command('отчёт')
        self.assertEqual([m for m,p in f.jobs()],['editMessageText']);self.assertIn('Синтетический отчёт',f.jobs()[0][1]['text'])
        self.assertNotIn('№',f.jobs()[0][1]['text'])
        settings=self.key(f,'Настройки');self.query(f,settings);self.assertIn('Внешний вид',f.jobs()[-2][1]['text'])
    def test_navigation_files_lists_only_authorized_stored_media(self):
        f=self.fixture();f.send(None,mid=1,photo=[{'file_id':'synthetic','file_unique_id':'synthetic'}],caption='Тестовое вложение')
        with f.store.db:f.store.db.execute("UPDATE ja_versions SET availability='stored'")
        f.clear();f.command('/tasks');self.query(f,self.key(f,'Файлы'))
        self.assertIn('Тестовое вложение',f.jobs()[-2][1]['text']);self.assertIn('file.',self.key(f,'Скачать'))
        f.command('/archive_delete 22');f.clear();f.command('/tasks');self.query(f,self.key(f,'Файлы'))
        self.assertNotIn('Тестовое вложение',repr(f.jobs()))
    def test_callback_bytes_and_help_registry(self):
        f=self.fixture();f.send('Купи молоко');f.command('/tasks');self.query(f,self.key(f,'Подробнее'))
        for method,payload in f.jobs():
            for row in payload.get('reply_markup',{}).get('inline_keyboard',[]):
                for item in row:self.assertLessEqual(len(item['callback_data'].encode()),64)
        from journal_commands import menu,help_text
        self.assertIn('settings',[i['command'] for i in menu()]);self.assertIn('/settings',help_text())

if __name__=='__main__':unittest.main()
