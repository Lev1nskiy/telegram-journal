
# Старые fixtures не зависят от реального времени суток. Новые MB tests включают планировщик явно.
import os
os.environ.setdefault('JOURNAL_MORNING_BRIEFING','0')
