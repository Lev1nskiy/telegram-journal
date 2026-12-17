"""Bounded encrypted cross-message resolution shared by text and ASR.

No archive sweep, external NLP, second scheduler, or per-module permissions.
All mutations run in the caller's existing profile transaction/worker.
"""
import hashlib
import re
from dataclasses import asdict,replace
from dialogue_state import deadline_fragments
from journal_nlp import normalize,morphology,temporal,Temporal,classify
from memory_eligibility import exclusion,time_fragment

TIME_NOUNS={'час','минута','день','утро','вечер','ночь','неделя','месяц','год','срок','время','отбой','отмена',
 'понедельник','вторник','среда','четверг','пятница','суббота','воскресенье','задача','поручение'}
TIME_NOUNS.update({'январь','февраль','март','апрель','май','июнь','июль','август','сентябрь','октябрь','ноябрь','декабрь'})
CONTEXT_FILLERS=re.compile(r'\b(?:тогда|только|лучше|теперь|пожалуйста|именно|давай|давайте|нужны|нужно|нужен|нужна|срок|дедлайн)\b',re.I)

def nouns(text):
 from russian_time import remove_clock_spans
 text=remove_clock_spans(normalize(text))
 values=set()
 for word in re.findall(r'[а-яa-z]+',normalize(text))[:120]:
  variants=morphology(word)
  if variants and variants[0][1]=='NOUN' and variants[0][0] not in TIME_NOUNS:
   values.add(variants[0][0])
 return values

class CrossMessageContext:
 def __init__(self,memory,owner,message,policy,now):
  self.m,self.s,self.owner,self.msg,self.policy,self.now=memory,memory.store,owner,message,policy,int(now)
  chat=message.get('chat')
  self.chat=chat.get('id') if isinstance(chat,dict) else None;self.cid=message.get('business_connection_id')
  count,hours=memory.context_settings(owner,self.chat)
  self.limit=min(50,max(1,count));self.seconds=min(3600,max(60,hours*3600))
  self.key=('memory_cross_v3',owner,self.chat)
  state=self.s.get(*self.key) or {}
  self.state=state if state.get('cid')==self.cid else {'cid':self.cid,'events':[],'applied':[]}
  self.state['events']=[e for e in self.state.get('events',[]) if e['date']>self.now-self.seconds]
  self.state['events']=sorted(self.state['events'],key=lambda e:(e['date'],e['mid']))[-self.limit:]
  self.reason='IGNORE'

 def valid(self,message=None):
  v=message or self.msg;stamp=v.get('date');mid=v.get('message_id');text=v.get('text')
  if not isinstance(v.get('chat'),dict) or not isinstance(v.get('from'),dict):return False
  reply=v.get('reply_to_message')
  if reply and (not isinstance(reply,dict) or self.m.restricted(reply)
      or (reply.get('chat') or {}).get('id')!=self.chat
      or reply.get('business_connection_id',self.cid)!=self.cid):return False
  return (type(self.owner) is int and self.s.get('owner')==self.owner and type(self.chat) is int
   and type(stamp) is int and type(mid) is int and mid>0 and isinstance(text,str) and 0<len(text)<=1200
   and not text.startswith('/') and not self.m.restricted(v) and not v.get('_journal_needs_confirmation')
   and (v.get('from') or {}).get('id') in (self.owner,self.chat)
   and self.s.get('conn',self.cid) is True and self.m.archive.access.allowed(self.owner,self.chat)
   and self.policy.get('mode')=='active' and self.policy.get('cid')==self.cid
   and max(self.policy.get('since',self.now+1),self.m.enabled_since(self.owner,self.chat),self.now-self.seconds)<=(stamp)<=self.now
   and stamp+self.policy['days']*86400>self.now)

 def save(self):
  self.state['events']=sorted(self.state['events'],key=lambda e:(e['date'],e['mid']))[-self.limit:]
  self.state['applied']=self.state['applied'][-100:]
  if self.state['events']:
   expires=min(max(e['date'] for e in self.state['events'])+self.seconds,
               min(e['date'] for e in self.state['events'])+self.policy['days']*86400)
   self.s.put(self.state,*self.key,expires_at=expires)
   self.m.archive.track_cache(self.key,self.owner,self.chat)
  else:self.s.forget(*self.key)

 def intent(self,text):
  t=normalize(text);d=classify(text,'owner' if self.msg['from']['id']==self.owner else 'peer',mode=self.m.mode(self.owner,self.chat))
  if self.msg['from']['id']==self.owner and re.fullmatch(r'(?:я\s+)?не смогу\s+(?:сегодня|завтра|послезавтра)(?:[.! ]*)',t):return 'AVAILABILITY_CONSTRAINT'
  from memory_v5 import lifecycle
  change = lifecycle(text, self.msg['from']['id'] == self.owner)
  if change:
   return change
  # Explicit local cancel/retraction of a just-discussed task ("Хотя не надо,
  # я уже купила") must reach the state transition before the past-report
  # sentence filter would reject the whole utterance.
  if '?' not in t and re.match(
      r'^(?:(?:хотя|ой|ну|ладно|вс[её]|да)\s+)?'
      r'(?:не\s+надо|не\s+нужно|уже\s+не\s+надо|не\s+актуально|'
      r'отменяем|отменяю|отмена|отбой|забей)\b', t):
   return 'CANCEL_TASK'
  if exclusion(text):return None
  if d.intent in ('uncertain','negation','quote_or_hypothetical','third_party','question'):return None
  if re.fullmatch(r'(?:только|именно|лучше)\s+(?:в\s+)?(?:pdf|docx?|xlsx?|csv|txt|zip)(?:[.! ]*)',t):return 'UPDATE_CONTENT'
  if re.fullmatch(r'(?:без срока|срок (?:убери|отмени)|убери (?:срок|напоминание))[.! ]*',t):return 'CLEAR_DEADLINE'
  if d.decision=='context' and d.intent in ('cancel','complete','confirmation'):
   return {'cancel':'CANCEL_TASK','complete':'COMPLETE_TASK','confirmation':'CONFIRM_TASK'}[d.intent]
  if nouns(t)&{'созвон','встреча','совещание','собеседование','занятие'} and not re.search(r'\b(?:нужн\w*|срок|лучше|только|перенес\w*)\b',t):
   return None  # A newly proposed meeting is not automatically a refinement.
  cleaned=CONTEXT_FILLERS.sub(' ',t);when=temporal(cleaned,self.msg['date'],self.m.zone(self.owner))
  if when.precision=='none':return None
  # A new explicit instruction/promise must still go through normal admission.
  if d.decision=='create' and (d.intent not in ('joint_plan','obligation') or nouns(t)):return None
  topic=nouns(cleaned)
  rest=cleaned
  for word in re.findall(r'[а-яa-z]+',cleaned):
   if nouns(word):rest=re.sub(r'\b'+re.escape(word)+r'\b',' ',rest)
  modal_topic=bool(topic and re.search(r'\b(?:нужн\w*|срок|дедлайн)\b',t))
  action_verbs=any(v[0][1] in ('VERB','INFN') and v[0][0]!='быть'
                   for w in re.findall(r'[а-яa-z]+',cleaned) if (v:=morphology(w)))
  if time_fragment(rest) or d.intent=='reschedule' or modal_topic and not action_verbs:return 'SET_DEADLINE'
  return None

 def record(self,kind,pending=False):
  mid=self.msg['message_id'];self.state['events']=[e for e in self.state['events'] if e['mid']!=mid]
  author=self.msg['from']['id']
  event={'mid':mid,'date':self.msg['date'],'author':author,'kind':kind,
         'recipient':self.owner if author!=self.owner else self.chat}
  if pending:
   event['message']={k:self.msg[k] for k in ('message_id','date','text','chat','from','business_connection_id','source_type','reply_to_message','audio_duration') if k in self.msg}
   if self.msg.get('reply_to_message'):
    reply=self.msg['reply_to_message']
    event['message']['reply_to_message']={k:reply[k] for k in ('message_id','chat','business_connection_id') if k in reply}
  self.state['events'].append(event)

 def targets(self,intent):
  stamp,mid=self.msg['date'],self.msg['message_id'];order=(stamp,mid)
  rows=[t for t in self.m.rows(self.owner,self.chat,active=True) if t['cid']==self.cid and t['deadline']>self.now
    and 0<=stamp-t.get('source_message_time',t['created_at'])<=self.seconds
    and (t.get('source_message_time',t['created_at']),t.get('source_mid',t['mid']))<order]
  if self.msg['from']['id']!=self.owner:
   rows=[t for t in rows if t.get('source_author_id',t.get('source_sender'))==self.msg['from']['id']]
  reply=self.msg.get('reply_to_message')
  if reply:
   if (not isinstance(reply,dict) or self.m.restricted(reply)
       or (reply.get('chat') or {}).get('id')!=self.chat or reply.get('business_connection_id',self.cid)!=self.cid):return []
   rows=[t for t in rows if reply.get('message_id') in t.get('related_ids',[])]
  elif self.state['events']:
   window={e['mid'] for e in self.state['events'] if (e['date'],e['mid'])<order}
   rows=[t for t in rows if window.intersection(t.get('related_ids',[]))]
  topic=nouns(self.msg['text'])
  if topic:
   rows=[t for t in rows if topic<=nouns(t['body'])
         and (reply or intent not in ('CANCEL_TASK','COMPLETE_TASK') or topic==nouns(t['body']))]
  elif not reply:
   # Last-created alone is insufficient; intervening ordinary speech blocks bare references.
   rows=[t for t in rows if not any(e['kind']=='other'
      and (t.get('context_last_at',t.get('source_message_time',t['created_at'])),t.get('context_last_mid',t.get('source_mid',t['mid'])))<(e['date'],e['mid'])<order
      for e in self.state['events'])]
  if intent=='MATCH_COMPLETION':
   from memory_v5 import matching_action
   rows=[t for t in rows if topic and t.get('assignee')=='owner' and matching_action(self.msg['text'],t['body'])]
  if intent=='AVAILABILITY_CONSTRAINT':
   from datetime import datetime
   from zoneinfo import ZoneInfo
   when=temporal(re.sub(r'^(?:я )?не смогу\s+','',normalize(self.msg['text'])),stamp,self.m.zone(self.owner))
   zone=ZoneInfo(self.m.zone(self.owner))
   rows=[t for t in rows if when.due and t.get('due') and datetime.fromtimestamp(t['due'],zone).date()==datetime.fromtimestamp(when.due,zone).date()]
  if intent=='CONFIRM_TASK' and self.msg['from']['id']!=self.owner:
   # Подтверждение собеседника может дополнить доказательства уже согласованного
   # владельцем срока. Оно не назначает владельца и не создаёт обязательство.
   rows=[t for t in rows if t['status']=='SCHEDULED' and t.get('assignee')=='owner'
         and any(e['mid']==t.get('context_last_mid') and e['author']==self.owner and e['kind']=='refinement' for e in self.state['events'])]
  if intent=='COMPLETE_TASK' and self.msg['from']['id']!=self.owner and not re.search(r'\bуже забрали\b',normalize(self.msg['text'])):return []
  return rows if len(rows)==1 else []

 def parsed_time(self,item):
  text=CONTEXT_FILLERS.sub(' ',normalize(self.msg['text']))
  when=temporal(text,self.msg['date'],self.m.zone(self.owner))
  # A clock-only refinement keeps an already explicit calendar date. Anchor old
  # relative words to the original message, never to ASR completion or today's date.
  from journal_nlp import MONTHS
  has_date=bool(re.search(r'\b(?:сегодня|завтра|послезавтра|через|понедельник\w*|вторник\w*|сред[уы]|четверг\w*|пятниц\w*|суббот\w*|воскресень\w*|недел\w*|месяц\w*)\b|\d+[./]\d+',text)
                or re.search(r'\b(?:'+'|'.join(MONTHS)+r')\b',text))
  old=item.get('temporal') or {}
  # Approved dated conversational refinement convention; not a global clock rule.
  if when.precision=='unknown' and re.search(r'\b(?:к трем|до трех)(?:\s+час(?:а|ов)?)?\b',text) and (has_date or old.get('due')):
   when=temporal(re.sub(r'\b(?:к трем|до трех)(?:\s+час(?:а|ов)?)?\b','до 15:00',text),self.msg['date'],self.m.zone(self.owner))
  if not has_date and old.get('due') and when.due:
   from datetime import datetime
   from zoneinfo import ZoneInfo
   zone=ZoneInfo(self.m.zone(self.owner));date=datetime.fromtimestamp(old['due'],zone)
   clock=datetime.fromtimestamp(when.due,zone)
   due=int(date.replace(hour=clock.hour,minute=clock.minute,second=0).timestamp());delta=due-when.due
   when=replace(when,due=due,end=when.end+delta if when.end else None,label=datetime.fromtimestamp(due,zone).strftime('%d.%m.%Y %H:%M')+when.label[16:])
  return when

 def handle(self,replay=False):
  if not self.valid():return False
  if self.multiple_deadlines(replay):return True
  intention=self.intent(self.msg['text'])
  if not intention:return False
  fingerprint=hashlib.sha256((str(self.msg['message_id'])+'|'+self.msg['text']).encode()).hexdigest()
  if fingerprint in self.state['applied']:self.reason='DUPLICATE_REFINEMENT';return True
  targets=self.targets(intention)
  if not targets:
   if intention=='CONFIRM_TASK':
    active=[t for t in self.m.rows(self.owner,self.chat,active=True) if t['cid']==self.cid
            and 0<=self.msg['date']-t.get('source_message_time',t['created_at'])<=self.seconds]
    reply=self.msg.get('reply_to_message') or {}
    explicit_new_reply=reply and not any(reply.get('message_id') in t.get('related_ids',[]) for t in active)
    if not active or explicit_new_reply:return False  # Proven archive/reply confirmation.
    self.reason='CLARIFY';self.record('refinement');self.save();return True
   self.reason='CLARIFY'
   if not replay:self.record('refinement',pending=True);self.save()
   return True
  if intention=='MATCH_COMPLETION':intention='COMPLETE_TASK'
  item=targets[0];old_due=item.get('due');old_assignee=item.get('assignee');old_status=item['status'];old_label=(item.get('temporal') or {}).get('label','не указан');when=None;status=None
  if intention=='AVAILABILITY_CONSTRAINT':
   when=Temporal(precision='unknown',expression=self.msg['text'],label='Срок требует согласования');status='NEEDS_CONFIRMATION'
  elif intention=='SET_DEADLINE':
   when=self.parsed_time(item)
   if when.due is None or when.precision in ('invalid','ambiguous','unknown') or not self.now<when.due<item['deadline']:
    self.reason='CLARIFY'
    if not replay:self.record('refinement',pending=True);self.save()
    return True
   if when.due==old_due:self.state['applied'].append(fingerprint);self.record('refinement');self.save();return True
   status='SCHEDULED' if item['assignee'] in ('owner','joint') else None
  elif intention=='CLEAR_DEADLINE':when=Temporal(label='не указан');status='PENDING'
  elif intention=='UPDATE_CONTENT':
   body=item['body']+' · '+self.msg['text'].strip()
   if len(body)>400:return True
   item['body']=body
  elif intention=='CANCEL_TASK':status='CANCELLED'
  elif intention=='COMPLETE_TASK':status='COMPLETED'
  elif intention=='CONFIRM_TASK':
   if re.search(r'на себя|займусь этим|это на мне',normalize(self.msg['text'])):item['assignee']='owner'
   status='SCHEDULED' if item.get('due') else 'PENDING'
  item['context_last_at']=self.msg['date'];item['context_last_mid']=self.msg['message_id']
  item['refinement_source_type']=self.msg.get('source_type','text')
  if intention=='CONFIRM_TASK' and old_status==status and old_assignee==item.get('assignee'):
   item['related_ids']=list(dict.fromkeys(item.get('related_ids',[])+[self.msg['message_id']]))[-32:]
   self.m.write(item);self.state['applied'].append(fingerprint);self.record('refinement');self.save();return True
  self.m.update_task(item,status=status,when=when,mid=self.msg['message_id'],now=self.now,notify=False)
  prefix='🕒 Срок задачи обновлён' if when and when.due else '✏️ Задача дополнена'
  if intention in ('CANCEL_TASK','COMPLETE_TASK'):prefix='📌 Задача обновлена'
  # Existing renderer and scoped outbox tagging remain in force.
  suffix=('\nБыло: '+old_label+'\nСтало: '+when.label if when else '')
  self.m.notify_task(item,prefix+suffix)
  self.state['applied'].append(fingerprint);self.record('refinement');self.save();self.reason=intention
  return True

 def multiple_deadlines(self,replay):
  fragments=deadline_fragments(self.msg['text'])
  if not fragments:return False
  parsed=[]
  for text in fragments:
   part=CrossMessageContext(self.m,self.owner,{**self.msg,'text':text},self.policy,self.now)
   if not nouns(text) or part.intent(text)!='SET_DEADLINE':return False
   parsed.append(part)
  changes=[]
  for part in parsed:
   targets=part.targets('SET_DEADLINE')
   if not targets:break
   item=targets[0];when=part.parsed_time(item)
   if when.precision in ('invalid','unknown','ambiguous') or not when.due or not self.now<when.due<item['deadline']:
    break
   changes.append((item,when))
  if len(changes)!=len(parsed) or len({item['id'] for item,_ in changes})!=len(parsed):
   self.reason='CLARIFY'
   if not replay:self.record('refinement',pending=True);self.save()
   return True
  fingerprint=hashlib.sha256((str(self.msg['message_id'])+'|'+self.msg['text']).encode()).hexdigest()
  if fingerprint in self.state['applied']:
   self.reason='DUPLICATE_REFINEMENT';return True
  for item,when in changes:
   if item.get('due')==when.due:continue
   old_label=(item.get('temporal') or {}).get('label','не указан')
   item.update(context_last_at=self.msg['date'],context_last_mid=self.msg['message_id'],
               refinement_source_type=self.msg.get('source_type','text'))
   status='SCHEDULED' if item['assignee'] in ('owner','joint') else None
   self.m.update_task(item,status=status,when=when,mid=self.msg['message_id'],now=self.now,notify=False)
   self.m.notify_task(item,'🕒 Срок задачи обновлён\nБыло: '+old_label+'\nСтало: '+when.label)
  self.state['applied'].append(fingerprint);self.record('refinement');self.save()
  self.reason='SET_MULTIPLE_DEADLINES'
  return True

 def after(self):
  if not self.valid():return
  source=self.msg['message_id'];rows=self.m.rows(self.owner,self.chat)
  if not any(e['mid']==source for e in self.state['events']):
   self.record('task' if any(source in t.get('related_ids',[]) for t in rows) else 'other')
  self.save()
  pending=[e['message'] for e in self.state['events'] if e.get('message')
           and (e['date'],e['mid'])>(self.msg['date'],source)]
  for message in sorted(pending,key=lambda v:(v['date'],v['message_id'])):
   resolver=CrossMessageContext(self.m,self.owner,message,self.policy,self.now)
   resolver.handle(replay=True)
