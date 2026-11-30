# Статус 2.4.5 RC · 01.12.2026

Memory Precision/Uncertainty и Cloud Voice код реализованы поверх 2.4.4. 199 unittest PASS, baseline 138 PASS, synthetic migration/old-code read и контроль multipart rollback PASS. Runtime stress 1000/5000/10000 на пяти профилях без ложных notices в финальном regression наборе. Синтетические scores не являются живой точностью.

Groq key/Free/ZDR организации и реальные ASR WER/CER — NOT RUN. Voice по умолчанию выключен. Новый серверный deploy/root/systemd/age restore/длительный живой QA не выполнены; рабочий VPS не изменён. [Полный релиз](RELEASE_2_4_5.md), [QA](QA_EVALUATION_2_4_5.md), [установка/откат](SERVERCHEAP_2_4_5.md), [Live QA](LIVE_QA_2_4_5.md).
