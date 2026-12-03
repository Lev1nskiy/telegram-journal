# Бюджет ресурсов LLM

Известны от владельца VPS: Ubuntu24.04.5, RAM3.8GiB, swap2GiB, диск31GiB. CPU/GPU/инструкции и текущая свободная память VPS не проверены. Windows-стенд16GiB/6 физических/12 логических ядер не эквивалентен VPS. GitHub runner больше VPS; cgroup отдельной модели не ограничивает суммарный Journal+OS.

Шаблон sidecar: один model process, ctx2048,1slot,1thread,CPUQuota100%,Nice10,MemoryHigh1280M,MemoryMax1536M,swap0. Это консервативный верхний предел экспериментального сервиса, а не подтверждённый production бюджет. Установщик проверяет x86_64/AVX2, MemTotal≥3800MiB, MemAvailable≥2304MiB, диск с запасом. Не прошедшая ресурсную проверку машина не получает модель. Точный профиль ресурса должен быть пересмотрен по измерению всего приложения, не по размеру GGUF.

В основном процессе: max1 inference, очередь16/profile, TTL120с, lease20с, deadline15с, circuit60с после3 ошибок. Архивирование/уведомления/контроль не ждут model process. Для активации обязательны одновременные ingress, notifications, E5 index/search, Voice и настоящий LLM с1/5/10/25/50 профилями на сопоставимом лимите всей системы, control p95≤3с. Этот комбинированный ресурсный gate пока NOT VERIFIED. До него selected=null и BASELINE.
