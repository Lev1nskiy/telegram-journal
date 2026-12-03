# Memory V4: проект следующего этапа

Основа — существующие jm_tasks/jm_sources/jm_parts и подтверждённый lifecycle. Новая сущность должна хранить evidence version/digest, assignee, action, temporal constraints, связи с reply/topic и expected task revision. Кандидат проходит детерминированную eligibility, семантическую проверку и пользовательское подтверждение. Нельзя создавать вторую задачу на временное уточнение; отмена/выполнение действуют только на однозначную связанную задачу.

MemoryV4Adapter.preview сейчас возвращает read-only предложение и expected revision. Никакой миграции задач или автоматического нового lifecycle в2.5.1 нет. Gate следующего этапа: frozen quality лучше baseline без потери precision, multi-task/role/temporal regression, privacy deletion, rollback и подтверждённый ресурсный запас.
