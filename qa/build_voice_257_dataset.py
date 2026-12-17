"""Build 200 unique synthetic Russian voice fixtures for 2.5.7 RC Voice QA.

Uses offline espeak-ng (synthetic TTS, never ASR) and ffmpeg/imageio-ffmpeg
only at fixture-authoring time.  No network, real recordings or user data are
used.  The generated manifest binds each OGG file to its reference transcript,
expected decision/task count, duration and SHA-256.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DEST = ROOT / "qa" / "voice_257"

TIMES = ["завтра", "сегодня вечером", "послезавтра", "через час", "через полчаса",
         "через два дня", "вечером", "утром", "после обеда", "к пяти", "до шести",
         "в пятницу", "в понедельник", "через неделю", "завтра в 15:00"]
ACTIONS = [
    ("купи", "молоко"), ("купи", "хлеб"), ("купи", "билеты"), ("купи", "продукты"),
    ("забери", "посылку"), ("забери", "документы"), ("забери", "справки"),
    ("позвони", "маме"), ("позвони", "врачу"), ("позвони", "в сервисный центр"),
    ("отправь", "отчёт"), ("отправь", "файл"), ("отправь", "договор аренды"),
    ("скинь", "фото чека"), ("скинь", "подтверждение брони"), ("пришли", "приглашение"),
    ("оплати", "интернет"), ("оплати", "счёт за воду"), ("оплати", "проездной"),
    ("проверь", "сервер"), ("проверь", "резервные копии"), ("проверь", "тикеты"),
    ("подготовь", "презентацию"), ("подготовь", "письмо клиенту"), ("подпиши", "акт"),
    ("подпиши", "договор"), ("закажи", "канцтовары"), ("оформи", "пропуск"),
    ("оформи", "страховку"), ("уточни", "сроки оплаты"), ("заполни", "анкету"),
    ("заполни", "форму заказа"), ("разбери", "входящие"), ("согласуй", "график"),
    ("согласуй", "смету"), ("забронируй", "переговорную"), ("запиши", "клиента"),
    ("найди", "договор"), ("загрузи", "таблицу"), ("сдай", "отчёт"),
    ("отвези", "документы"), ("приготовь", "ужин"), ("вышли", "приглашение"),
    ("почини", "принтер"), ("сверь", "остатки"), ("обнови", "резюме"),
    ("обнови", "контакты"), ("проверь", "баланс"), ("оплати", "штраф"),
    ("купи", "лекарства"), ("забери", "баланс"),
]
INF_ACTIONS = [
    ("оплатить", "интернет"), ("отправить", "отчёт"), ("забрать", "посылку"),
    ("позвонить", "маме"), ("подготовить", "презентацию"), ("подписать", "акт"),
    ("проверить", "сервер"), ("заказать", "канцтовары"), ("оформить", "пропуск"),
    ("купить", "хлеб"), ("купить", "молоко"), ("скинуть", "фото чека"),
    ("согласовать", "график"), ("заполнить", "анкету"), ("сдать", "отчёт"),
    ("забрать", "документы"), ("обновить", "резюме"), ("найти", "договор"),
    ("проверить", "резервные копии"), ("забронировать", "переговорную"),
]
FUTURE_ACTIONS = [
    ("отправлю", "отчёт"), ("оплачу", "интернет"), ("заберу", "посылку"),
    ("позвоню", "маме"), ("подготовлю", "презентацию"), ("подпишу", "акт"),
    ("проверю", "сервер"), ("закажу", "канцтовары"), ("оформлю", "пропуск"),
    ("куплю", "хлеб"), ("скину", "фото чека"), ("согласую", "график"),
    ("заполню", "анкету"), ("сдам", "отчёт"), ("обновлю", "резюме"),
]


def build_cases():
    cases = []
    seen = set()

    def add(ref, role, expected_task, category, expected_tasks=0):
        key = " ".join(ref.casefold().replace("ё", "е").split())
        if key in seen:
            return False
        seen.add(key)
        cases.append({
            "id": f"V257-{len(cases)+1:04d}", "reference": ref.strip(), "role": role,
            "expected_task": bool(expected_task), "category": category,
            "expected_tasks": expected_tasks if expected_task else 0,
        })
        return True

    # 150 answerable voice commands across diverse structures.
    count = 0
    index = 0
    while count < 70:
        prep, obj = ACTIONS[index % len(ACTIONS)]
        tm = TIMES[index % len(TIMES)]
        prefix = ("", "Слушай, ", "Пожалуйста, ", "Так, ", "Короче, ")[index % 5]
        ref = f"{prefix}{prep} {obj} {tm}".strip()
        index += 1
        if add(ref, "peer", True, "task_imperative", 1):
            count += 1
    count = 0
    index = 0
    while count < 25:
        inf, obj = INF_ACTIONS[index % len(INF_ACTIONS)]
        tm = TIMES[index % len(TIMES)]
        frame = index % 4
        ref = (f"Можешь {tm} {inf} {obj}?" if frame == 0 else
               f"Сможешь {tm} {inf} {obj}?" if frame == 1 else
               f"Пожалуйста, {tm} {inf} {obj}" if frame == 2 else
               f"Не мог бы ты {tm} {inf} {obj}?")
        index += 1
        if add(ref, "peer", True, "task_polite_request", 1):
            count += 1
    count = 0
    index = 0
    while count < 20:
        inf, obj = INF_ACTIONS[index % len(INF_ACTIONS)]
        tm = TIMES[(index + 1) % len(TIMES)]
        frame = index % 4
        ref = (f"Напомни мне {tm} {inf} {obj}" if frame == 0 else
               f"Напомни, пожалуйста, {tm} {inf} {obj}" if frame == 1 else
               f"Не забудь {tm} {inf} {obj}" if frame == 2 else
               f"Не забудь, пожалуйста, {tm} {inf} {obj}")
        index += 1
        if add(ref, "peer", True, "task_reminder", 1):
            count += 1
    count = 0
    index = 0
    while count < 15:
        fut, obj = FUTURE_ACTIONS[index % len(FUTURE_ACTIONS)]
        tm = TIMES[(index + 2) % len(TIMES)]
        ref = (f"Я {tm} {fut} {obj}" if index % 3 == 0 else
               f"{tm} я {fut} {obj}" if index % 3 == 1 else
               f"Я {tm} обещаю {fut} {obj}")
        index += 1
        if add(ref, "owner", True, "task_owner_commitment", 1):
            count += 1
    multi_pairs = [
        "Купи хлеб, забери посылку", "Оплати интернет; проверь сервер",
        "Отправь отчёт, позвони маме", "Забери документы; подпиши акт",
        "Купи молоко, вынеси мусор", "Подготовь презентацию; согласуй график",
        "Проверь сервер, обнови резюме", "Оформи пропуск; закажи канцтовары",
        "Сдай отчёт, уточни сроки", "Забронируй переговорную; найди договор",
    ]
    for item in multi_pairs:
        add(item, "peer", True, "task_multitask", 2)
    hard_positives = [
        "Купи хлеб, дай бог успеешь до закрытия",
        "Дай мне завтра книгу",
        "Сделай милость, купи молоко",
        "Купи, блять, уже этот хлеб",
        "Сходи за хлебом и забери заказ",
        "Купи хлеб, забери посылку до шести и позвони мне вечером",
        "Напомни мне завтра про экзамен",
        "Сможешь к пятнице оформить страховку?",
        "Завтра утром нужно забрать посылку",
        "Обещаю завтра отправить отчёт",
    ]
    for item in hard_positives:
        expected_tasks = 3 if item.startswith("Купи хлеб, забери посылку") else 2 if item.startswith("Сходи за хлебом") else 1
        add(item, "owner" if item.startswith("Обещаю") else "peer", True, "task_hard_positive", expected_tasks)

    # 50 negative / non-actionable voice messages.
    negatives = [
        ("Дай бог", "optative_wish"), ("Не дай бог", "optative_wish"),
        ("Дай бог всё получится", "optative_wish"), ("Дай бог, чтобы получилось", "optative_wish"),
        ("Не дай бог опоздать", "optative_wish"), ("Господи, помоги", "optative_wish"),
        ("Господи, помоги, пожалуйста", "optative_wish"), ("Боже упаси", "optative_wish"),
        ("Бог даст", "optative_wish"), ("Хорошего дня", "greeting_wish"),
        ("Удачи", "greeting_wish"), ("Спокойной ночи", "greeting_wish"),
        ("Доброе утро", "greeting_wish"), ("С днем рождения", "greeting_wish"),
        ("Приятного аппетита", "greeting_wish"), ("Иди нахуй", "emotional_reaction"),
        ("Да пошло оно нахуй", "emotional_reaction"), ("Убей меня, какой ужас", "emotional_reaction"),
        ("Ну давай, конечно", "emotional_reaction"), ("Ага, сейчас", "emotional_reaction"),
        ("Пиздец", "emotional_reaction"), ("Какой кошмар", "emotional_reaction"),
        ("Блядь, какой ужас", "emotional_reaction"), ("Да ладно", "emotional_reaction"),
        ("Скажи честно, это нормально?", "question"),
        ("Ты уже оплатил интернет?", "question"), ("Ты отправил отчёт?", "question"),
        ("Как дела?", "question"), ("Где ты сейчас?", "question"),
        ("Что насчёт документов?", "question"), ("Почему не отвечаешь?", "question"),
        ("Ты видел новости?", "question"), ("Можно вопрос?", "question"),
        ("Представь себе", "discourse_formula"), ("Сделай милость", "discourse_formula"),
        ("Будь добр", "discourse_formula"), ("Короче, расскажи", "discourse_formula"),
        ("Не забудь, какой сегодня день", "reminder_without_action"),
        ("Держи меня семеро", "idiom"), ("Он сказал: купи хлеб", "quote_direct"),
        ("Мама сказала: «Оплати интернет»", "quote_direct"),
        ("Допустим, купи он машину", "hypothetical"),
        ("Если бы завтра надо было отправить отчёт, я бы отправил", "hypothetical"),
        ("Представь, что завтра встречаешься с клиентом", "hypothetical"),
        ("Он сказал, что завтра всё отправит", "reported_speech"),
        ("Петя сказал, что купит хлеб", "reported_speech"),
        ("Пусть он купит хлеб", "third_party"),
        ("Он должен завтра отправить отчёт", "third_party"),
        ("Я попросил его купить хлеб", "third_party"),
        ("Они собираются оплатить счёт", "third_party"),
    ]
    for ref, category in negatives:
        add(ref, "peer", False, category, 0)
    if len(cases) != 200:
        raise SystemExit(f"Expected exactly 200 unique voice cases, got {len(cases)}")
    return cases


def synth_cases(cases, dest):
    import espeakng_loader
    import imageio_ffmpeg

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    dest.mkdir(parents=True, exist_ok=True)
    lib = espeakng_loader.load_library()
    lib.espeak_Initialize.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    lib.espeak_Initialize.restype = ctypes.c_int
    rate = lib.espeak_Initialize(2, 0, espeakng_loader.get_data_path().encode(), 0)
    if rate <= 0 or lib.espeak_SetVoiceByName(b"ru") != 0:
        raise RuntimeError("Russian espeak voice unavailable")
    chunks = []
    callback = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.c_void_p)

    @callback
    def collect(samples, n, events):
        if samples and n:
            chunks.append(ctypes.string_at(samples, n * 2))
        return 0

    lib.espeak_SetSynthCallback(collect)
    lib.espeak_Synth.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint, ctypes.c_int,
                                 ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    from voice_asr import ogg_duration

    manifest = []
    with tempfile.TemporaryDirectory() as folder:
        for case in cases:
            chunks.clear()
            text = case["reference"]
            encoded = text.encode("utf-8") + b"\0"
            buffer = ctypes.create_string_buffer(encoded)
            if lib.espeak_Synth(buffer, len(encoded), 0, 1, 0, 1, None, None) != 0:
                raise RuntimeError("synthesis failed for " + case["id"])
            lib.espeak_Synchronize()
            wav = Path(folder) / "speech.wav"
            with wave.open(str(wav), "wb") as stream:
                stream.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                stream.writeframes(b"".join(chunks))
            output = dest / (case["id"] + ".ogg")
            subprocess.run(
                [ffmpeg, "-v", "error", "-i", str(wav), "-ac", "1", "-ar", "48000",
                 "-c:a", "libopus", "-b:a", "24k", "-y", str(output)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            raw = output.read_bytes()
            manifest.append({
                **case, "file": output.name, "duration": ogg_duration(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "origin": "synthetic Russian espeak-ng; authored reference text",
                "license": "CC0-1.0", "asr_reference_only": True,
            })
    (dest / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"cases": len(manifest), "files": len(list(dest.glob('*.ogg'))),
                      "manifest_sha256": hashlib.sha256((dest / 'manifest.json').read_bytes()).hexdigest(),
                      "total_bytes": sum((dest / item["file"]).stat().st_size for item in manifest)},
                     ensure_ascii=False))


def main():
    cases = build_cases()
    if "--manifest-only" in sys.argv:
        print(json.dumps({"cases": len(cases), "sample": cases[:3]}, ensure_ascii=False))
        return
    synth_cases(cases, DEST)


if __name__ == "__main__":
    main()
