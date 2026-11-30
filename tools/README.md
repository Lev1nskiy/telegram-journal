# Offline NLP tools

Synthetic-only dataset generation, classifier training, validation calibration and quality/performance evaluation live here. Install requirements-nlp.lock for training; production needs only requirements.lock.

Run build_nlp_dataset.py, evaluate_nlp.py, calibrate_nlp.py, evaluate_runtime_nlp.py, build_context_dataset.py and evaluate_context.py in that order. evaluate_challenge.py and evaluate_temporal.py record separate coverage. No script reads production profiles or contacts Telegram. See ../docs/NLP_DATASET.md and ../docs/PERFORMANCE_REPORT.md.
