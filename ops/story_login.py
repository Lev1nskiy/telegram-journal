"""Устаревший внутренний активатор. Интерактивный сбор пароля Telegram отключён."""
import secrets
import sys
import time


def activate(vault, owner, session):
    # Запрос отправляет тот же владелец через свой личный чат.
    with vault.lock:
        vault.db.execute("BEGIN IMMEDIATE")
        try:
            state = vault.get(owner)
            if not session or not state or state["mode"] != "personal" or state["until"] <= time.time():
                raise PermissionError("Нет действующего запроса")
            vault.put(dict(owner=owner, epoch=secrets.token_hex(16), session=session,
                           mode="watch", snapshots={}))
        except BaseException:
            vault.db.rollback()
            raise


if __name__ == "__main__":
    sys.exit("Интерактивный вход с паролем отключён: используйте официальный QR-вход /login без 2FA.")
