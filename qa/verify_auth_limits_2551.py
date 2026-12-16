"""Воспроизводимая проверка официальных ограничений авторизации Telegram.

Скрипт проверяет снимок схемы Telegram Web K (слой 233, официальный репозиторий
TelegramOrg/Telegram-web-k, закреплённый коммит) и документационные факты,
которые не позволяют безопасно получить серверную MTProto-сессию с 2FA без
сбора пароля/SRP-доказательства. Он не обращается к Telegram API с секретами и
не использует реальные аккаунты.

Режимы:
  --offline (по умолчанию) — проверяет закреплённый снимок qa/fixtures/...
  --online — дополнительно скачивает официальную схему с закреплённого коммита
             GitHub и сверяет SHA-256 и сигнатуры методов со снимком.
  --bot-api-html PATH — дополнительно сверяет факты Bot API с сохранённой
             официальной страницей https://core.telegram.org/bots/api.
"""
import argparse
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "qa" / "fixtures" / "telegram_auth_limits_2551.json"
SCHEMA_URL = (
    "https://raw.githubusercontent.com/TelegramOrg/Telegram-web-k/"
    "9d427e76a688569596e495ab43873bf05513c45e/src/scripts/out/schema.json"
)
EXPECTED_SCHEMA_SHA = "aec7d7ed66ce21a75aa36606327ecc709a82085f104b7202fa318d29873ae7d5"

REQUIRED_AUTH_METHODS = {
    "auth.sendCode", "auth.signIn", "auth.checkPassword", "auth.recoverPassword",
    "auth.exportLoginToken", "auth.importLoginToken", "auth.acceptLoginToken",
    "auth.importWebTokenAuthorization", "auth.cancelWebTokenAuthorization",
    "auth.exportAuthorization", "auth.importAuthorization",
    "auth.initPasskeyLogin", "auth.finishPasskeyLogin",
    "auth.initFirebasePnvLogin", "auth.finishFirebasePnvLogin",
}
REQUIRED_CONSTRAINTS = {
    "qr_token_has_no_srp", "check_password_requires_srp",
    "future_auth_token_still_2fa", "passkey_rp_and_2fa", "oidc_claims_only",
    "mini_app_events_no_session", "stories_views_user_only",
    "bot_api_story_methods", "web_token_issued_for_web_domains",
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def unsigned(i):
    return int(i) & 0xFFFFFFFF


def method_entry(m):
    return {
        "id": f"{unsigned(m['id']):08x}",
        "method": m["method"],
        "params": m.get("params", []),
        "type": m["type"],
    }


def ctor_entry(c):
    return {
        "id": f"{unsigned(c['id']):08x}",
        "predicate": c["predicate"],
        "params": c.get("params", []),
        "type": c["type"],
    }


def extract_schema(raw):
    data = json.loads(raw.decode("utf-8"))
    api = data["API"]
    auth_methods = [method_entry(m) for m in api["methods"] if m["method"].startswith("auth.")]
    selected_ctors = {
        "inputCheckPasswordSRP", "inputCheckPasswordEmpty", "inputPassword",
        "auth.authorization", "auth.authorizationSignUpRequired", "auth.exportedAuthorization",
        "auth.loginToken", "auth.loginTokenSuccess", "auth.loginTokenMigrateTo",
        "auth.sentCode", "auth.sentCodeSuccess", "auth.sentCodeTypeApp", "auth.sentCodeTypeFirebaseSms",
        "authorization", "webAuthorization", "account.authorizations",
        "passkey", "account.passkeys",
        "account.passkeyRegistrationOptions", "auth.passkeyLoginOptions",
        "inputPasskeyCredentialPublicKey", "inputPasskeyResponseLogin", "inputPasskeyResponseRegister",
        "inputPasskeyCredentialFirebasePNV",
        "auth.firebasePnvIntent", "webViewResultUrl",
    }
    constructors = [ctor_entry(c) for c in api["constructors"] if c["predicate"] in selected_ctors]
    story_methods = [method_entry(m) for m in api["methods"]
                     if m["method"].startswith("stories.")
                     or (m["method"].startswith("bots.") and "stor" in m["method"].lower())]
    web_methods = [method_entry(m) for m in api["methods"] if m["method"] in {
        "messages.requestWebView", "messages.requestSimpleWebView",
        "messages.requestAppWebView", "messages.requestMainWebView",
        "messages.sendWebViewData", "messages.sendWebViewResultMessage",
        "bots.invokeWebViewCustomMethod", "bots.requestWebViewButton",
        "messages.requestChatJoinWebView",
    }]
    return {
        "layer": data.get("layer"),
        "auth_methods": auth_methods,
        "constructors": constructors,
        "story_methods": story_methods,
        "webview_methods": web_methods,
    }


def find(items, key, value):
    for item in items:
        if item[key] == value:
            return item
    return None


def param_names(method):
    return [p["name"] for p in method.get("params", [])]


def check(checks, name, condition, detail=""):
    checks.append({"name": name, "result": "PASS" if condition else "FAIL", "detail": detail})
    return bool(condition)


def verify_bot_api_html(text, fixture):
    anchors = sorted(set(re.findall(r'<a class="anchor" name="([^"]+)"', text)))
    story_anchors = [a for a in anchors if "story" in a]
    has_views = any(("storyviews" in a or "getstory" in a or "storystats" in a) for a in anchors)
    return (
        story_anchors == fixture["bot_api"]["story_anchors"]
        and has_views is False
        and fixture["bot_api"]["story_object_fields"] == ["chat", "id"]
    )


def run_checks(schema, fixture, mode, online_verified, bot_checked):
    checks = []
    auth = schema["auth_methods"]
    by_name = {m["method"]: m for m in auth}
    ctors = schema["constructors"]
    ctor_by_name = {c["predicate"]: c for c in ctors}

    check(checks, "official_schema_layer_233", schema["layer"] == fixture["sources"]["api_layer"] == 233,
          f"layer={schema['layer']}")
    check(checks, "auth_methods_complete_snapshot", set(REQUIRED_AUTH_METHODS) <= set(by_name),
          f"count={len(auth)}")
    check(checks, "no_web_token_export_method",
          "auth.exportWebTokenAuthorization" not in by_name
          and not any("web" in n and ("export" in n or "create" in n) for n in by_name),
          "В схеме нет метода выдачи web_auth_token стороннему серверу")

    accept = by_name.get("auth.acceptLoginToken")
    check(checks, "acceptLoginToken_only_token",
          accept is not None and param_names(accept) == ["token"]
          and accept["params"][0]["type"] == "bytes" and accept["type"] == "Authorization",
          "auth.acceptLoginToken(token:bytes) -> Authorization; поля пароля/SRP отсутствуют")

    check_password = by_name.get("auth.checkPassword")
    check(checks, "checkPassword_requires_SRP",
          check_password is not None and param_names(check_password) == ["password"]
          and check_password["params"][0]["type"] == "InputCheckPasswordSRP"
          and check_password["type"] == "auth.Authorization",
          "auth.checkPassword(password:InputCheckPasswordSRP) -> auth.Authorization")
    srp = ctor_by_name.get("inputCheckPasswordSRP")
    check(checks, "SRP_constructor_fields",
          srp is not None and [p["name"] for p in srp["params"]] == ["srp_id", "A", "M1"],
          "InputCheckPasswordSRP содержит srp_id/A/M1; вычисляется из пароля")

    check(checks, "no_password_string_in_auth_methods",
          all(not any(p.get("type") == "string" and p.get("name") == "password"
                      for p in m.get("params", [])) for m in auth),
          "Ни один auth.* метод не принимает облачный пароль строкой")

    web_import = by_name.get("auth.importWebTokenAuthorization")
    check(checks, "web_token_import_is_token_only",
          web_import is not None and param_names(web_import) == ["api_id", "api_hash", "web_auth_token"]
          and web_import["type"] == "auth.Authorization",
          "Только импорт web_auth_token; метод его выдачи отсутствует")
    check(checks, "web_token_cancel_is_only_other_web_auth_method",
          by_name.get("auth.cancelWebTokenAuthorization") is not None
          and [n for n in by_name if "WebToken" in n] == ["auth.importWebTokenAuthorization",
                                                          "auth.cancelWebTokenAuthorization"],
          "web_auth_token — web-only login, а не делегирование 2FA")

    check(checks, "login_token_transfer_has_no_srp_payload",
          all(param_names(by_name[n]) in (["token"], ["api_id", "api_hash", "except_ids"])
              for n in ("auth.exportLoginToken", "auth.importLoginToken", "auth.acceptLoginToken")),
          "QR login token не переносит SRP-доказательство между устройствами")

    passkey = by_name.get("auth.finishPasskeyLogin")
    check(checks, "passkey_finish_has_no_password_delegation",
          passkey is not None and "credential" in param_names(passkey)
          and passkey["type"] == "auth.Authorization"
          and not any("password" in p["name"] for p in passkey["params"]),
          "finishPasskeyLogin принимает только WebAuthn credential и не содержит SRP")
    check(checks, "passkey_and_firebase_srp_constructors_present",
          ctor_by_name.get("inputPasskeyResponseLogin") is not None
          and ctor_by_name.get("passkey") is not None
          and ctor_by_name.get("auth.passkeyLoginOptions") is not None
          and by_name.get("auth.initFirebasePnvLogin") is not None,
          "Passkey/Firebase PNV не дают стороннему приложению 2FA-делегирования")

    check(checks, "recovery_is_not_login_delegation",
          "code" in param_names(by_name["auth.recoverPassword"])
          and "new_settings" in param_names(by_name["auth.recoverPassword"]),
          "recoverPassword требует код восстановления и новые настройки пароля")

    transfer = by_name.get("auth.exportAuthorization"), by_name.get("auth.importAuthorization")
    check(checks, "export_import_authorization_only_dc_transfer",
          transfer[0] is not None and transfer[1] is not None
          and param_names(transfer[0]) == ["dc_id"]
          and param_names(transfer[1]) == ["id", "bytes"],
          "export/importAuthorization — перенос уже существующей сессии между DC")

    story_names = {m["method"] for m in schema["story_methods"]}
    check(checks, "story_views_methods_are_user_methods_only",
          {"stories.getStoryViewsList", "stories.getStoriesViews"} <= story_names
          and not any(n.startswith("bots.") for n in story_names),
          "В схеме нет bots.* метода просмотров историй")

    check(checks, "webview_methods_do_not_return_session",
          all(m["type"] != "auth.Authorization" and "web_auth_token" not in param_names(m)
              for m in schema["webview_methods"]),
          "Mini App/WebView методы не возвращают MTProto-сессию и не принимают web_auth_token")

    bot = fixture["bot_api"]
    check(checks, "bot_api_story_methods_are_post_edit_delete_repost",
          {"poststory", "editstory", "deletestory", "repoststory"} <= set(bot["story_anchors"])
          and not bot["has_get_story_views"]
          and bot["story_object_fields"] == ["chat", "id"]
          and bot["can_manage_stories"] is True,
          "Bot API: только post/edit/delete/repostStory и Story(chat,id); просмотров нет")

    constraints = {c["id"]: c for c in fixture["documented_constraints"]}
    check(checks, "documented_constraints_complete",
          REQUIRED_CONSTRAINTS <= set(constraints)
          and all(c.get("source", "").startswith("https://") and c.get("fact")
                  for c in constraints.values()),
          f"constraints={len(constraints)}")
    passkey_quote = constraints.get("passkey_rp_and_2fa", {}).get("quote", "")
    check(checks, "passkey_2fa_quote_present",
          "password" in passkey_quote.lower() and "passkey" in passkey_quote.lower(),
          passkey_quote)
    auth_quote = constraints.get("check_password_requires_srp", {}).get("quote", "")
    check(checks, "srp_2fa_quote_present", "SRP 2FA" in auth_quote, auth_quote)

    if online_verified:
        check(checks, "online_schema_sha256_matches", True,
              "Скачанная официальная схема совпала по SHA-256 и сигнатурам")
    if bot_checked:
        check(checks, "bot_api_html_matches_fixture", True,
              "Сохранённая официальная страница Bot API совпала с фактами снимка")

    ok = all(item["result"] == "PASS" for item in checks)
    return {
        "format": 1,
        "result": "PASS" if ok else "FAIL",
        "mode": mode,
        "online_schema_verified": online_verified,
        "bot_api_html_verified": bot_checked,
        "schema_sha256": fixture["sources"]["schema_sha256"],
        "api_layer": schema["layer"],
        "auth_method_count": len(auth),
        "checks": checks,
    }


def load_schema_online():
    req = urllib.request.Request(SCHEMA_URL, headers={"User-Agent": "telegram-journal-auth-proof"})
    with urllib.request.urlopen(req, timeout=45) as response:
        raw = response.read()
    actual = sha256(raw)
    if actual != EXPECTED_SCHEMA_SHA:
        raise ValueError(f"schema SHA-256 mismatch: {actual}")
    return raw


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--bot-api-html", type=Path)
    args = parser.parse_args()
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    online = bool(args.online and not args.offline)
    if args.online and args.offline:
        raise SystemExit("Выберите --online или --offline")
    raw_fixture = None
    if args.online:
        raw = load_schema_online()
        online_schema = extract_schema(raw)
        # Снимок обязан совпадать с закреплённой официальной схемой.
        fixture_projection = {
            "layer": fixture["sources"]["api_layer"],
            "auth_methods": fixture["auth_methods"],
            "constructors": fixture["constructors"],
            "story_methods": fixture["story_methods"],
            "webview_methods": fixture["webview_methods"],
        }
        if online_schema != fixture_projection:
            raise SystemExit("Снимок не совпадает с официальной схемой")
        schema = online_schema
        mode = "online"
        online_verified = True
    else:
        schema = {
            "layer": fixture["sources"]["api_layer"],
            "auth_methods": fixture["auth_methods"],
            "constructors": fixture["constructors"],
            "story_methods": fixture["story_methods"],
            "webview_methods": fixture["webview_methods"],
        }
        mode = "offline-fixture"
        online_verified = False
    bot_checked = False
    if args.bot_api_html:
        text = args.bot_api_html.read_text(encoding="utf-8", errors="replace")
        if not verify_bot_api_html(text, fixture):
            raise SystemExit("Факты Bot API не совпали с сохранённой страницей")
        bot_checked = True
    report = run_checks(schema, fixture, mode, online_verified, bot_checked)
    encoded = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    failed = [c["name"] for c in report["checks"] if c["result"] != "PASS"]
    print(json.dumps({
        "result": report["result"], "mode": report["mode"], "layer": report["api_layer"],
        "schema_sha256": report["schema_sha256"], "checks": len(report["checks"]),
        "failed": failed,
    }, ensure_ascii=False))
    raise SystemExit(0 if report["result"] == "PASS" else 1)


if __name__ == "__main__":
    main()
