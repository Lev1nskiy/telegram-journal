# QA нового интерфейса поиска

qa/test_deep_search_ui_251.py покрывает DSUI01–24: нумерация, выбранный version, source/context, граница страниц, возврат без requery, настройки, удаление без переназначения кнопки, forged/foreign/stale,64байта, быстрый повтор, длинныйHTML/emoji, отсутствиеLLM, fallback budget, expiration и message binding. qa/test_delivery_251.py проверяет настоящий async outbox: edit unavailable→одинsend, not modified→безsend, fallback timeout→UNKNOWN безretry. Старые search/UI/access tests сохранены.

Синтетический FixtureEncoder используется только для lifecycle UI, не качества E5. Отдельный смешанный стенд запускает настоящий E5 и Voice HTTP mocks. examples/demo-251.html создан реальными render-функциями на синтетических данных. Live Telegram/iPhone — NOT VERIFIED.
