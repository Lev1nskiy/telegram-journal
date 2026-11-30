# Статус 30.11.2026

Telegram Journal 2.4.3 RC — Telegram-Native Access Architecture, ветка release/servercheap-2.4.3, база 79b06bd (2.4.2 RC). Реализованы автоматическое обнаружение/стандартное хранение, обновлённый onboarding, исправления уведомлений/выдач, миграция и installer. Новая цепочка событий и Mini App не добавлены.

100 unittest на Python 3.12.3, сохранение двух настоящих baseline-профилей и replay acknowledged inbox проверены синтетически. Парная HTTPX MockTransport нагрузка 2/5/10/25/50/100, 45-секундный slow recipient, 60-секундный soak выполнены. [Отчёт](QA_2_4_3.md).

Рабочий ServerCheap не обновлялся. Нет нового живого QA 2.4.3, полного root/systemd/age прогона и многодневной проверки. [Протокол](LIVE_QA_2_4_3.md). SHA и PR сообщаются после публикации. Никакой автоматический merge в main не выполняется.
