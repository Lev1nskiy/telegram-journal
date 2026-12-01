# Performance 2.4.5.2

Среда: Python3.12.14/Linux glibc2.41, не ServerCheap Ubuntu24.04. Синтетические данные/HTTPX transport; версия baseline запускается отдельным процессом. Фоновые проверки делили host, абсолютные цифры не capacity SLA.

[Paired 2/5/10/25/50/100-user core](qa-2452/runtime-paired.json): candidate command P95 0.073/0.256/0.520/1.215/2.419/4.769s против baseline0.075/0.253/0.521/1.226/2.412/4.782s. Integrity и inbox draining PASS. 45s delayed recipient не заблокировал другого: ~72ms candidate vs71ms baseline. 25–100 simultaneous bursts не достигают ориентира P95<1s; это явно ограничивает capacity claims.

[Chat stress](qa-2452/stress-candidate.json), [baseline](qa-2452/stress-baseline.json): 1000/5000/10000 сообщений по5 зашифрованным профилям, 5/25/50 реальных поручений; 0 false notices, 0 duplicates, restart/integrity PASS. Clock observer заменён на non-recording lambda: прежние 289MiB были сильно искажены накоплением unittest Mock time.time calls. Итоговые raw CPU/RSS в файлах, нет заявления об отсутствии production leak.

[Cross-message](qa-2452/cross-postrepair.json): handler/Voice completion+NLP+SQLite P50/P95/P99 ≈2.66/5.65/7.93ms, peak process RSS≈80.5MiB. Это mock-ASR pipeline, не latency Groq. Окно≤50/1h, model singleton, существующий bounded worker pool.

Ранее начатые15min/1h прогоны прерваны правками или перезапуском среды и НЕ считаются PASS. Только отдельный завершённый soak report подтверждает свой фактический интервал; 1/6/24h NOT RUN. Нет disk-I/O/SLO/cloud-queue capacity measurements на VPS.

Завершённый short core soak: 120s, source hashes unchanged, SQLite integrity и accepted==processed PASS. [Raw report](qa-2452/soak-final.json). Это командное ядро с HTTPX mock; не1h и не длительная ASR/Memory нагрузка.
