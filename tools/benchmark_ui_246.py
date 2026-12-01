"""Controlled rendering benchmark, notification sizes and resource observations. No API calls."""
import argparse
import hashlib
import json
import resource
import statistics
import subprocess
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from journal_renderer import edit_card, task_manager
from journal_diff import units

CASES=[('word','Отправь отчёт сегодня','Отправь отчёт завтра'),('number','Оплата 1500 рублей в 17:00','Оплата 1750 рублей в 18:30'),
 ('punctuation','Хорошо','Хорошо.'),('emoji','Привет 👩🏽‍💻','Привет 👩🏽‍💻 👍'),('multiline','Первая строка\nВторая','Первая строка\nНовая вторая'),
 ('link','Адрес https://example.org/a','Адрес https://example.org/b'),('long','Пример текста. '*250,'Новая версия. '*250),
 ('repeated','а б '*900,'б а '*900)]

class Plain(HTMLParser):
 def __init__(self):super().__init__();self.text=''
 def handle_data(self,t):self.text+=t

def visible(t):p=Plain();p.feed(t);return units(p.text)
def stats(values):
 values=sorted(values)
 return {'p50_ms':statistics.median(values)*1000,'p95_ms':values[min(len(values)-1,int(len(values)*.95))]*1000,'p99_ms':values[min(len(values)-1,int(len(values)*.99))]*1000}

def main():
 p=argparse.ArgumentParser();p.add_argument('--baseline-dir',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 samples=[];rows=[];start=time.perf_counter();cpu=time.process_time()
 for name,before,after in CASES:
  old={'message_text':before,'sent_at':1796032800,'sender_name':'Синтетический автор','sender_username':'synthetic'}
  new=dict(old,message_text=after,edited_at=1796032860)
  code='''import sys,json
sys.path.insert(0,sys.argv[1])
import bot_22_experimental as b
class Store:
 def __init__(self):self.text=[]
 def send(self,method,**payload):self.text.append(payload['text'])
s=Store();before,after=json.loads(sys.argv[2]);b.notification(s,11,'✏️ Сообщение изменено','Синтетический автор (@synthetic)',1,quotes=(('Было',before),('Стало',after)))
print(json.dumps(s.text))'''
  baseline=json.loads(subprocess.check_output([sys.executable,'-c',code,str(a.baseline_dir),json.dumps([before,after])],text=True))
  modes={}
  for mode in ('detailed','inline','compact'):
   timing=[]
   for _ in range(12):
    t=time.perf_counter();card=edit_card(old,new,mode=mode);timing.append(time.perf_counter()-t)
   samples.extend(timing)
   modes[mode]={'visible_utf16_first_page':visible(card.text),'pages':card.pages,'initial_messages':1,**stats(timing)}
   assert visible(card.text)<=4096
  rows.append({'case':name,'baseline_messages':len(baseline),'baseline_visible_utf16_all_messages':sum(map(visible,baseline)),'candidate':modes})
 items=[{'id':f'{i:012x}','body':'Синтетическая задача '+str(i),'created_at':1796032800,'status':'SCHEDULED','due':1796032800+i*60,'revision':1,'source_name':'Синтетический диалог'} for i in range(200)]
 tasks=[]
 for _ in range(100):
  t=time.perf_counter();task_manager(items,now=1796032860);tasks.append(time.perf_counter()-t)
 report={'kind':'SYNTHETIC_RENDERING_NOT_TELEGRAM_LATENCY','baseline_sha':'636a20cb88a427b392017191150339fd00016f6a','notification_comparison':rows,
  'render_aggregate':stats(samples),'task_manager_200_tasks':stats(tasks),'cpu_seconds':time.process_time()-cpu,'wall_seconds':time.perf_counter()-start,
  'peak_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,'clients':{'iOS':'NOT_TESTED','Android':'NOT_TESTED','Desktop':'NOT_TESTED','light_dark':'NOT_TESTED'},
  'notes':['First-page sizes are not a reduction of retained content. All pages remain navigable.','Repeated case deliberately stresses exact sequence alignment. No Telegram/Groq requests.','RSS is this process high-water mark on the shared Linux executor, not VPS runtime RAM.']}
 a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k not in ('notification_comparison',)},ensure_ascii=False))
if __name__=='__main__':main()
