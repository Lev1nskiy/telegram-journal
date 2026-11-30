"""Offline Russian synthetic TTS fixtures. espeak-ng is synthesis, never local ASR.

Research-only espeakng-loader==0.2.4 and ffmpeg required. No cloud requests.
"""

import ctypes, json, subprocess, tempfile, wave, hashlib, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import espeakng_loader

CASES = [
    ("instruction", "Забери документы завтра в семнадцать часов.", "peer", "create"),
    ("polite", "Не мог бы ты передать документы?", "peer", "create"),
    ("future_question", "Оплатишь интернет завтра?", "peer", "create"),
    ("owner_promise", "Я завтра отправлю отчёт.", "owner", "create"),
    ("peer_promise", "Я завтра отправлю отчёт.", "peer", "ignore"),
    ("delegation", "Отправь мне отчёт завтра.", "owner", "ignore"),
    ("conversation", "Мы сейчас ужинаем, на улице очень холодно.", "peer", "ignore"),
    ("negation", "Не покупай молоко завтра.", "peer", "ignore"),
    (
        "multi",
        "Забери документы завтра, потом позвони преподавателю, а вечером отправь мне презентацию.",
        "peer",
        "create",
    ),
    ("correction", "Оплати интернет завтра, нет, послезавтра.", "peer", "create"),
    ("number", "Напомни позвонить маме через пять минут.", "owner", "create"),
    ("slang", "Скинь пожалуйста доки завтра вечером, блять.", "peer", "create"),
    ("technical", "Проверь сервер и обнови конфигурацию завтра.", "peer", "create"),
    ("cancel", "Отбой, документы уже забрали.", "peer", "context"),
    ("wish", "Вот бы нам поехать в отпуск.", "peer", "ignore"),
    ("joint", "Давай завтра созвонимся в восемнадцать часов.", "peer", "suggest"),
]
ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "nlp/voice"
DEST.mkdir(exist_ok=True)


def main():
    lib = espeakng_loader.load_library()
    lib.espeak_Initialize.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
    ]
    lib.espeak_Initialize.restype = ctypes.c_int
    rate = lib.espeak_Initialize(2, 0, espeakng_loader.get_data_path().encode(), 0)
    if rate <= 0 or lib.espeak_SetVoiceByName(b"ru") != 0:
        raise RuntimeError("Russian synthesis unavailable")
    chunks = []
    callback = ctypes.CFUNCTYPE(
        ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.c_void_p
    )

    @callback
    def collect(samples, n, events):
        if samples and n:
            chunks.append(ctypes.string_at(samples, n * 2))
        return 0

    lib.espeak_SetSynthCallback(collect)
    lib.espeak_Synth.argtypes = [
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_uint,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    rows = []
    with tempfile.TemporaryDirectory() as f:
        for ident, text, role, decision in CASES:
            chunks.clear()
            encoded = text.encode() + b"\0"
            buffer = ctypes.create_string_buffer(encoded)
            if lib.espeak_Synth(buffer, len(encoded), 0, 1, 0, 1, None, None) != 0:
                raise RuntimeError("Synthesis failed")
            lib.espeak_Synchronize()
            wav = Path(f) / "speech.wav"
            with wave.open(str(wav), "wb") as w:
                w.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                w.writeframes(b"".join(chunks))
            output = DEST / (ident + ".ogg")
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(wav),
                    "-ac",
                    "1",
                    "-ar",
                    "48000",
                    "-c:a",
                    "libopus",
                    "-b:a",
                    "24k",
                    "-y",
                    str(output),
                ],
                check=True,
            )
            from voice_asr import ogg_duration

            raw = output.read_bytes()
            rows.append(
                {
                    "id": ident,
                    "file": output.name,
                    "reference": text,
                    "role": role,
                    "expected_decision": decision,
                    "expected_tasks": 3
                    if ident == "multi"
                    else int(decision in ("create", "suggest")),
                    "duration": ogg_duration(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "origin": "synthetic Russian espeak-ng; authored reference text",
                    "license": "CC0-1.0",
                }
            )
        # Explicit controls: no transcript is invented for these.
        for ident, source in (
            ("silence", "anullsrc=r=48000:cl=mono"),
            ("noise", "anoisesrc=color=pink:sample_rate=48000:amplitude=0.1"),
        ):
            output = DEST / (ident + ".ogg")
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    source,
                    "-t",
                    "5",
                    "-c:a",
                    "libopus",
                    "-y",
                    str(output),
                ],
                check=True,
            )
            raw = output.read_bytes()
            rows.append(
                {
                    "id": ident,
                    "file": output.name,
                    "reference": "",
                    "role": "peer",
                    "expected_decision": "ignore",
                    "expected_tasks": 0,
                    "duration": 5,
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "origin": "synthetic ffmpeg signal",
                    "license": "CC0-1.0",
                }
            )
    actions={'instruction':[['забрать']],'polite':[['передать']],'future_question':[['оплатить']],'owner_promise':[['отправить']], 'multi':[['забрать'],['позвонить'],['отправить']], 'correction':[['оплатить']],'number':[['позвонить']],'slang':[['отправить']],'technical':[['проверить','обновить']],'joint':[['созвониться']]}
    for row in rows:
        row['expected_action_lemmas']=actions.get(row['id'],[])
        row['expected_assignee']='joint' if row['id']=='joint' else 'owner' if row['expected_action_lemmas'] else None
    lib.espeak_Terminate()
    (DEST / "manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + "\n"
    )
    print(len(rows), "synthetic Ogg/Opus files")


if __name__ == "__main__":
    main()
