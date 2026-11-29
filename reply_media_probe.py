"""Single-use, consent-gated experiment with an exact known test-file digest."""
import base64
import hashlib
import hmac
import re
import secrets
import time
from concurrent.futures import ThreadPoolExecutor

from archive_media import MediaUnavailable
from dialog_archive import is_ephemeral, media_info

WINDOW_SECONDS = 120
RESULT_SECONDS = 600
MAX_BYTES = 5 * 1024 * 1024
FORMATS = {"photo": "jpg", "video": "mp4", "video_note": "mp4"}


class ReplyMediaProbe:
    def __init__(self, store, configured_chat, fetch):
        self.store = store
        self.test_chat = configured_chat
        self.enabled = type(configured_chat) is int and configured_chat > 0
        self.fetch = fetch
        self.future = None
        self.worker = None
        # Arming and results deliberately do not survive a process restart.
        with store.db:
            self.clear()

    def clear(self):
        for key in ("probe_session", "probe_pending", "probe_result"):
            self.store.forget(key)

    def session(self):
        policy = self.store.archive.policy(self.store.get("owner"), self.test_chat) if self.store.archive else {}
        if policy.get("mode") == "blocked":
            self.clear()
            return None
        session = self.store.get("probe_session")
        if session and session.get("connection") and self.store.get("conn", session["connection"]) is not True:
            self.clear()
            return None
        return session

    def command(self, text: str) -> bool:
        parts = text.split()
        if not parts or parts[0] not in ("/probe_arm", "/probe_status", "/probe_off", "/probe_export"):
            return False
        owner = self.store.get("owner")
        if not owner or not self.enabled:
            if owner:
                self.store.say(owner, "Эксперимент выключен. Нужен настроенный тестовый чат.")
            return True
        command = parts[0]
        session = self.session()
        if command == "/probe_off":
            self.clear()
            self.store.say(owner, "Эксперимент выключен. Временная тестовая копия удалена.")
        elif command == "/probe_status":
            self.store.say(owner, "Эксперимент: " + (session["status"] if session else "выключен") + ".")
        elif command == "/probe_export":
            result = self.store.get("probe_result")
            if not session or not result or result["session"] != session["id"]:
                self.store.say(owner, "Проверенная тестовая копия недоступна.")
            else:
                self.store.send("sendDocument", chat_id=owner, _probe_result=session["id"])
        elif (len(parts) != 2 or re.fullmatch(r"[a-fA-F0-9]{64}", parts[1]) is None):
            self.store.say(owner, "Формат: /probe_arm SHA256_тестового_файла.")
        elif self.future is not None:
            self.store.say(owner, "Предыдущий запрос ещё завершается. Повтори включение позже.")
        else:
            policy = self.store.archive.policy(owner, self.test_chat) if self.store.archive else {}
            if policy.get("mode") == "blocked":
                self.store.say(owner, "Для этого чата отозвано согласие. Эксперимент недоступен.")
                return True
            self.clear()
            now = int(time.time())
            code = secrets.token_urlsafe(12)
            self.store.put({
                "id": secrets.token_hex(12), "code": code, "sha256": parts[1].lower(),
                "status": "ожидание согласия", "since": now, "until": now + WINDOW_SECONDS,
            }, "probe_session", expires_at=now + WINDOW_SECONDS)
            self.store.say(owner, "Тест на 120 секунд для чата " + str(self.test_chat) + ". "
                           "Отправитель должен согласиться на попытку скачивания своего тестового файла "
                           "и временную копию на 10 минут, затем написать в вашем диалоге:\n"
                           "/probe_consent " + code + "\n"
                           "После подтверждения отправитель присылает свой тестовый материал, "
                           "а ты отвечаешь на него до просмотра. Сохранится только копия с указанным SHA-256.")
        return True

    def observe(self, kind: str, message: dict, now: float) -> bool:
        chat = message.get("chat") or {}
        if not self.enabled or chat.get("id") != self.test_chat or chat.get("type") != "private":
            return False
        owner = self.store.get("owner")
        sender = message.get("from") or {}
        if sender.get("is_bot") or message.get("sender_business_bot"):
            return False
        if kind == "business_message" and sender.get("id") == self.test_chat:
            text = (message.get("text") or "").strip()
            if text == "/archive_revoke":
                self.clear()
                return False
            if text.startswith("/probe_consent"):
                session = self.session()
                if (session and session["status"] == "ожидание согласия"
                        and hmac.compare_digest(text.encode(), ("/probe_consent " + session["code"]).encode())):
                    session.update(status="ожидание ответа", connection=message["business_connection_id"])
                    self.store.put(session, "probe_session", expires_at=session["until"])
                    self.store.say(owner, "Согласие на тест получено. Ожидается один ответ на тестовый материал.")
                return True
        session = self.session()
        if (kind != "business_message" or not session or session["status"] != "ожидание ответа"
                or message.get("business_connection_id") != session.get("connection")
                or sender.get("id") != owner or self.future is not None):
            return False
        original = message.get("reply_to_message")
        if not isinstance(original, dict):
            return False
        original_sender = original.get("from") or {}
        original_chat = original.get("chat") or {}
        stamp = original.get("date")
        if (original_sender.get("id") != self.test_chat or original_sender.get("is_bot")
                or original.get("sender_business_bot") or original_chat.get("id") != self.test_chat
                or original.get("business_connection_id", session["connection"]) != session["connection"]
                or type(stamp) is not int or not session["since"] <= stamp <= now
                or not original.get("message_id") or "paid_media" in original):
            return False
        medium, media = media_info(original, FORMATS)
        if medium not in FORMATS or not (original.get("has_protected_content") or is_ephemeral(original)):
            return False
        file_id = media.get("file_id")
        if not isinstance(file_id, str) or not file_id:
            return False
        session["status"] = "попытка"
        self.store.put(session, "probe_session", expires_at=session["until"])
        self.store.put({"session": session["id"], "file_id": file_id, "medium": medium},
                       "probe_pending", expires_at=session["until"])
        return False

    def step(self) -> bool:
        with self.store.db:
            session = self.session()
            if not session:
                self.clear()
            if self.future is not None:
                job, task = self.future
                if not task.done():
                    return True
                self.future = None
                if session and session["id"] == job["session"]:
                    self.finish(session, job, task)
                else:
                    try:
                        task.result()
                    except Exception:
                        pass
                return False
            job = self.store.get("probe_pending")
            if not session or not job or job["session"] != session["id"]:
                return False
            self.store.forget("probe_pending")
        # Only the existing main polling process schedules this one bounded request.
        if self.worker is None:
            self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="journal-test-probe")
        self.future = (job, self.worker.submit(self.fetch, job["file_id"], MAX_BYTES))
        return True

    def finish(self, session: dict, job: dict, task) -> None:
        owner = self.store.get("owner")
        try:
            data, suffix = task.result()
            if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
                raise MediaUnavailable("invalid_test_size")
            digest = hashlib.sha256(data).hexdigest()
            if not hmac.compare_digest(digest, session["sha256"]):
                session["status"] = "данные получены, контрольная сумма отличается"
                self.store.say(owner, "API вернул " + str(len(data)) + " байт. SHA-256: " + digest
                               + ". С контрольным файлом не совпало, тестовая копия отброшена. "
                               "Для фотографии причиной может быть преобразование Telegram.")
            else:
                until = int(time.time()) + RESULT_SECONDS
                session.update(status="контрольная сумма совпала", until=until)
                self.store.put({
                    "session": session["id"], "sha256": digest,
                    "suffix": suffix if isinstance(suffix, str) and re.fullmatch(r"[a-zA-Z0-9]{1,10}", suffix)
                    else FORMATS[job["medium"]],
                    "bytes": base64.b64encode(data).decode("ascii"),
                }, "probe_result", expires_at=until)
                self.store.say(owner, "Тест успешен: получено " + str(len(data))
                               + " байт, SHA-256 совпал. Копия зашифрована на 10 минут. "
                               "Получить её: /probe_export. Удалить: /probe_off.")
        except Exception as error:
            code = getattr(error, "code", None)
            reason = error.reason if isinstance(error, MediaUnavailable) else "request_failed"
            session["status"] = "запрос завершился ошибкой"
            self.store.say(owner, "Тестовый запрос завершился ошибкой"
                           + (" API " + str(code) if type(code) is int else "")
                           + " (" + reason + "). Автоматического повтора нет.")
        session.pop("code", None)
        self.store.put(session, "probe_session", expires_at=session["until"])

    def upload(self, identity: str):
        session = self.session()
        result = self.store.get("probe_result")
        if not session or not result or session["id"] != identity or result["session"] != identity:
            return None
        raw = base64.b64decode(result["bytes"], validate=True)
        if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), result["sha256"]):
            self.clear()
            return None
        return "document", result["suffix"], raw

    def close(self):
        with self.store.db:
            self.clear()
        if self.worker is not None:
            self.worker.shutdown(wait=False, cancel_futures=True)
