# IntelligenceRouter

Router использует существующие classify, exclusion и time_fragment. Неизвестная роль → AMBIGUOUS; семантическое исключение → NO_ACTION; отсылка или временное уточнение при переданных task refs → CONTEXT_REQUIRED; достаточно уверенный baseline create без task refs → FAST_PATH; другие потенциальные действия/отсылки → LLM_REQUIRED; остальное → NO_ACTION.

SECURITY_REJECTED обеспечивается до router отказом ContextBuilder/read_source. FALLBACK фиксируется при ошибке provider/валидатора/deadline. FAST_PATH не меняет прежний baseline lifecycle: это способ пропустить лишний shadow inference. LLM confidence не используется как разрешение. В2.5.1 никакая ветка router не выполняет model-driven мутацию задач.
