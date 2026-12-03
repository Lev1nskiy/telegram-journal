"""Синтетическая HTML-демонстрация из настоящих Telegram render-функций."""
import argparse,sys
from html import escape
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from qa import test_morning_briefing_251 as morning,test_deep_search_ui_251 as search


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();cards=[]
    fixture=morning.MorningTest();fixture.setUp()
    try:
        for n,due in enumerate((fixture.now-3600,fixture.now+3600,fixture.now+86400,None),1):fixture.task(n,due)
        cards.append(('Утренняя сводка',fixture.b.render(11,fixture.now)))
        cards.append(('Настройки сводки',fixture.b.settings_card(11,lambda action:action)))
    finally:fixture.doCleanups()
    fixture=search.DetailTest();fixture.setUp()
    try:
        fixture.seed();cards.append(('Результаты поиска',fixture.card()));fixture.pick(1);cards.append(('Выбранное сообщение',fixture.card()))
        fixture.callback('detail.context');cards.append(('Контекст',fixture.card()));fixture.callback('detail.source');cards.append(('Источник',fixture.card()))
        fixture.callback('search_settings');cards.append(('Настройки поиска',fixture.card()))
    finally:fixture.doCleanups()
    parts=[]
    for title,card in cards:
        keys=''.join('<div class="row">'+''.join('<button>'+escape(b['text'])+'</button>' for b in row)+'</div>' for row in card.keyboard)
        parts.append('<section><h2>'+escape(title)+'</h2><div class="phone"><article>'+card.text.replace('\n','<br>')+'</article>'+keys+'</div></section>')
    html='''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Telegram Journal 2.5.1 — синтетическая демонстрация</title>
<style>body{font:16px system-ui;background:#edf3f7;color:#142939;margin:24px}h1{font-size:25px}main{display:flex;flex-wrap:wrap;gap:25px}section{width:370px}h2{font-size:18px}.phone{padding:15px;background:#dbe7ef;border-radius:20px}article{background:white;border-radius:14px;padding:16px;line-height:1.45;overflow-wrap:anywhere}blockquote{margin:8px 0;padding:7px;border-left:3px solid #4d91b9;background:#f1f7fb}.row{display:flex;gap:5px;margin-top:5px}button{flex:1;border:0;border-radius:7px;background:#fff;padding:10px 6px;color:#176292;font:13px system-ui}p{max-width:850px}</style>
<h1>Telegram Journal 2.5.1 RC</h1><p>Синтетические данные и настоящие render-функции. Кнопки демонстрационные. Это HTML-предпросмотр; Live Telegram/iPhone не проверены.</p><main>'''+''.join(parts)+'</main></html>\n'
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_bytes(html.encode());print(str(a.output))


if __name__=='__main__':main()
