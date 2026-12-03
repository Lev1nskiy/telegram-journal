"""Реальные закреплённые E5/ONNX cross-encoder, синтетические тематические gold.

Порог выбирается по целым validation-темам; test-темы не участвуют в выборе.
Отчёт не выдаёт один авторский набор за независимую разметку production.
"""
import argparse,hashlib,json,sys,time,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import numpy as np,psutil
from qa.research_search_250 import fetch
from qa.benchmark_search_250 import model
from search_reranker import Reranker

TOPICS=[
 ('погода','За окном холодно и сильный ветер|Завтра обещают дождь и снег|На улице мороз минус двадцать|Утром было пасмурно и сыро|Всю ночь шёл снег и дул ветер|Сегодня потеплело до плюс пяти'),
 ('оплата сервера','Хостинг нужно продлить до пятницы|Счёт за VPS оплатили картой|Аренда виртуальной машины стоит тысячу в месяц|Пришла квитанция за облачный сервер|Платёж за хостинг успешно прошёл|Срок аренды VPS истекает завтра'),
 ('документы для поездки','Загранпаспорт уже готов|Для визы нужна справка из банка|Распечатай билеты на самолёт|Проверь срок действия паспорта|Собрали бумаги для получения визы|Страховку для путешествия прислали на почту'),
 ('учебная презентация','Подготовь слайды к семинару|Защита доклада будет завтра|Добавь диаграмму на третий слайд|Отправь преподавателю материалы выступления|Нужен файл PowerPoint для зачёта|Проверь список литературы на последнем слайде'),
 ('заказ продуктов','Купи молоко и хлеб|Закажи овощи в доставке|Нужны яйца и сыр к завтраку|Список покупок для ужина готов|В магазине закончилась гречка|Доставка еды приедет вечером'),
 ('встреча у вокзала','Встреть меня у входа на станцию|Поезд прибывает на вторую платформу|Жду тебя возле железнодорожного вокзала|Подъеду к кассам станции в пять|Увидимся у выхода с перрона|Такси остановится у здания вокзала'),
 ('ремонт компьютера','У ноутбука сломался экран|Замени оперативную память в ПК|Мастер починил системный блок|Компьютер не включается после замены диска|Вентилятор ноутбука слишком шумит|Нужно отнести компьютер в сервис'),
 ('запись к врачу','Запишись на приём к терапевту|Свободное окно у стоматолога в пятницу|Нужна консультация кардиолога|В регистратуре назначили время осмотра|Врач принимает по предварительной записи|Результаты анализов отнесём доктору'),
 ('фотографии с отпуска','Пришли снимки с моря|Альбом из путешествия сохранил на диск|На фото с пляжа получился красивый закат|Скачай фотографии из поездки в горы|Кадры с экскурсии уже обработаны|Отпускные фотографии лежат в общей папке'),
 ('резервная копия базы','Сохрани бэкап SQLite на отдельный диск|Архив с данными зашифрован|Проверь восстановление базы из копии|Вчера сделали резервирование данных|Резервную базу перенесли на второй сервер|Автоматический бэкап завершился успешно'),
 ('доставка посылки','Курьер привезёт коробку завтра|Забери отправление в пункте выдачи|Трек посылки обновился утром|Пакет прибыл на склад перевозчика|Заказ можно получить по коду|Доставка задержалась на два дня'),
 ('расписание занятий','Первая пара завтра в девять|Семинар перенесли на среду|Лекция по математике будет в аудитории семь|В пятницу занятия отменены|Преподаватель изменил время практики|Расписание на неделю выложили на сайте'),
]
JUNK=['Хорошего рабочего дня, солнце','До 17:00 завтра','Привет как дела','Одевайся теплее','Задача создана: подготовить презентацию','891de3c7-1716-4188-a3f1-aabb95c98661.mp4','Спасибо, всё отлично','Договорились','Да, конечно','Вот это да','Поехали домой','Купи себе мозги']

def metrics(rows):
    tp=sum(v['accepted'] and v['gold'] for v in rows);fp=sum(v['accepted'] and not v['gold'] for v in rows);fn=sum(not v['accepted'] and v['gold'] for v in rows);tn=sum(not v['accepted'] and not v['gold'] for v in rows)
    p=tp/max(1,tp+fp);r=tp/max(1,tp+fn)
    return dict(precision=p,recall=r,f1=2*p*r/max(1e-15,p+r),tp=tp,fp=fp,fn=fn,tn=tn,hard_negative_false_positive=fp/max(1,fp+tn))
def main():
    p=argparse.ArgumentParser();p.add_argument('--work',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--reranker',default='mmarco-minilm-int8');a=p.parse_args();a.work.mkdir(exist_ok=True,parents=True);a.output.parent.mkdir(exist_ok=True,parents=True)
    registry=json.loads((ROOT/'search_rerankers.json').read_bytes());spec=registry['models'][a.reranker];folder=a.work/a.reranker
    for name,record in spec['files'].items():fetch(record['url'],folder/name,record['sha256'])
    encoder=model(a.work/'e5');encoder.load();reranker=Reranker(spec,folder,protected=False)
    docs=[text for _,texts in TOPICS for text in texts.split('|')]+JUNK;vectors=encoder.encode(docs,batch_size=8);rows=[];latencies=[]
    for qi,(query,_) in enumerate(TOPICS):
        vector=encoder.encode([query],query=True)[0];similarity=vectors@vector
        start=time.monotonic();scores=[]
        for begin in range(0,len(docs),20):scores.extend(reranker.scores(query,docs[begin:begin+20]))
        latencies.append(time.monotonic()-start)
        for di,(text,cos,score) in enumerate(zip(docs,similarity,scores)):
            rows.append(dict(query_id=qi,document_id=di,split='validation' if qi<6 else 'test',gold=di//6==qi and di<72,e5_cosine=float(cos),cross_encoder_logit=score,junk=di>=72))
    validation=[v for v in rows if v['split']=='validation'];grid=[]
    for threshold in (-6.,-4.,-2.,0.,2.,4.,6.):
        result=metrics([{**v,'accepted':v['cross_encoder_logit']>=threshold} for v in validation]);grid.append(dict(threshold=threshold,**result))
    candidates=[v for v in grid if v['precision']>=.95];selected=max(candidates,key=lambda v:(v['recall'],v['threshold'])) if candidates else max(grid,key=lambda v:v['f1']);cutoff=selected['threshold']
    reports={}
    for split in ('validation','test'):
        current=[v for v in rows if v['split']==split]
        reports[split]=dict(e5_baseline=metrics([{**v,'accepted':v['e5_cosine']>=.825} for v in current]),e5_conservative=metrics([{**v,'accepted':v['e5_cosine']>=.9} for v in current]),cross_encoder=metrics([{**v,'accepted':v['cross_encoder_logit']>=cutoff} for v in current]))
    test=reports['test']['cross_encoder'];quality=test['precision']>=.95 and test['recall']>=.85 and test['hard_negative_false_positive']<=.05
    report=dict(format=1,model=spec,selected_threshold=cutoff,selection_grid=grid,reports=reports,observations=rows,quality_gate='PASS' if quality else 'NO_GO',inference_seconds_for_84_pairs=latencies,rss_bytes=psutil.Process().memory_info().rss,corpus_sha256=hashlib.sha256(json.dumps([TOPICS,JUNK],ensure_ascii=False).encode()).hexdigest(),corpus_origin='Авторская синтетическая разметка, не production и не независимый human audit',limits='Проверка пар, не end-to-end ранжирование: recall candidate pool, reply-context и нагрузка проверяются отдельно')
    a.output.write_bytes((json.dumps(report,ensure_ascii=False,indent=2)+'\n').encode());print(json.dumps({k:v for k,v in report.items() if k in ('quality_gate','reports','selected_threshold','rss_bytes','inference_seconds_for_84_pairs')}))
if __name__=='__main__':main()
