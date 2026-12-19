"""Validated public-code replacement with a code-only rollback descriptor."""
import argparse
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path


def safe_path(root, name):
    path = Path(name)
    if (path.is_absolute() or not path.parts or any(p in (".", "..") for p in path.parts)
            or any(p.startswith(".") and p != ".gitignore" for p in path.parts)
            or path.suffix.lower() in (".key", ".pem", ".sqlite", ".sqlite3", ".db", ".age")):
        raise ValueError("Release contains a private or unsafe path")
    result = root / path
    if result.resolve() != root.resolve() / path:
        raise ValueError("Symlinks cannot expand the release scope")
    return result


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest(root):
    files = {}
    for line in (root / "SHA256SUMS").read_text().splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match or match[2] in files:
            raise ValueError("Invalid or repeated release manifest entry")
        path = safe_path(root, match[2])
        if not path.is_file() or path.is_symlink() or digest(path) != match[1]:
            raise ValueError("Release file checksum mismatch")
        files[match[2]] = match[1]
    required = {"broadcast_audience.py", "broadcast_admin.py", "broadcast_automation.py", "deployment_events.py", "release_announcements.py", "release_notes.json", "ops/migrate_248.py", "ops/prepare_rollback_248.py", "ops/deployment_receipt_248.py", "ops/baseline_2_4_7.sha256", "memory_eligibility.py", "memory_multitask.py", "voice_asr.py", "voice_memory.py", "voice_runtime.py", "bot_22_experimental.py", "dialog_archive.py", "reply_media_probe.py", "archive_media.py",
                "journal_broadcast.py", "journal_storage.py", "russian_time.py", "ops/migrate_247.py", "ops/prepare_rollback_247.py", "journal_ui.py", "journal_renderer.py", "journal_diff.py", "archive_search.py", "journal_memory.py", "memory_tasks.py", "journal_nlp.py", "journal_commands.py", "journal_classifier.py",
                "nlp/intent-v1.json.gz", "nlp/model-v1.sha256", "journal_accounts.py", "journal_diagnostics.py", "event_inspector.py",
                "ops/release_files.py", "journal_runtime.py", "journal_transport.py", "journal_access.py", "ops/check_inbox.py", "ops/check_health.py"}
    if not required.issubset(files):
        raise ValueError("Incomplete release manifest")
    version_source=(root/'bot_22_experimental.py').read_text(encoding='utf-8')
    rc254='VERSION = "2.5.4 RC"' in version_source
    rc255='VERSION = "2.5.5 RC"' in version_source
    rc2551='VERSION = "2.5.5.1 RC"' in version_source
    rc2552='VERSION = "2.5.5.2 RC"' in version_source
    rc256='VERSION = "2.5.6 RC"' in version_source
    rc2561='VERSION = "2.5.6.1 RC"' in version_source
    rc2562='VERSION = "2.5.6.2 RC"' in version_source
    rc257='VERSION = "2.5.7 RC"' in version_source
    rc258='VERSION = "2.5.8 RC"' in version_source
    rc2581='VERSION = "2.5.8.1 RC"' in version_source
    if (rc258 or rc2581) and not {'journal_screen.py','ops/install_258.sh','ops/migrate_258.py','ops/observe_258.sh',
                      'qa/linux_release_258.py','qa/run_hosted_release_258.sh','qa/test_interface_258.py',
                      'qa/benchmark_ui_258.py','tools/build_kit_258.py','tools/verify_kit_258.py',
                      'docs/RELEASE_READINESS_258.md','docs/DEPLOYMENT_258.md','docs/ROLLBACK_258.md'} <= files.keys():
        raise ValueError('Неполный релиз 2.5.8')
    if rc2581 and 'ops/install_2581.sh' not in files:
        raise ValueError('Неполный хотфикс 2.5.8.1')
    rc2571=rc258 or rc2581 or 'VERSION = "2.5.7.1 RC"' in version_source
    if (rc256 or rc2561 or rc2562 or rc257 or rc2571) and not {'reminders_engine.py','reminders_llm.py','reminders_shadow.py',
                      'ops/migrate_256.py','qa/build_reminders_benchmark_256.py',
                      'qa/benchmark_reminders_256.py','qa/clear_scenarios_256.py',
                      'qa/test_reminders_256.py','docs/REMINDERS_BASELINE_AUDIT_256.md',
                      'docs/REMINDERS_ARCHITECTURE_256.md','docs/RELEASE_256.md',
                      'docs/QA_256.md','docs/LIVE_QA_256.md'}<=files.keys():
        raise ValueError('Неполный релиз 2.5.6')
    if (rc2561 or rc2562 or rc257 or rc2571) and not {
        'reminders_engine.py','reminders_llm.py','reminders_shadow.py',
        'ops/migrate_256.py','ops/migrate_2561.py','ops/voice_attestation.py','ops/voice_real_qa.py',
        'voice_asr.py','voice_runtime.py','voice_memory.py','voice_availability.py',
        'qa/test_voice_attestation_2561.py','qa/test_voice_provider_2561.py',
        'qa/test_voice_queue_2561.py','qa/test_voice_reminders_2561.py',
        'qa/test_voice_privacy_notify_2561.py','qa/test_voice_runtime_resilience_2561.py',
        'qa/test_task_manager_consistency_2561.py',
        'docs/RELEASE_2561.md','docs/QA_2561.md','docs/LIVE_QA_2561.md',
        'docs/ATTESTATION_AUDIT_2561.md','docs/VOICE_ROOT_CAUSE_2561.md','docs/VOICE_ARCHITECTURE_2561.md',
        'docs/VOICE_PROVIDER_POLICY_2561.md','docs/VOICE_REAL_PROVIDER_QA_2561.md',
        'docs/VOICE_RECOVERY_GUIDE.md','ops/voice.env.example',
        'ops/baseline_2_5_2.sha256','qa/deployment_smoke_catalog.json',
    } <= files.keys():
        raise ValueError('Incomplete 2.5.6.1 hotfix release manifest')
    if (rc257 or rc2571) and not {
        'memory_intent_v2.py', 'memory_typo.py', 'search_intent.py',
        'ops/install_257.sh', 'ops/migrate_257.py', 'ops/baseline_2_5_6_2.sha256',
        'qa/build_memory_257_dataset.py', 'qa/build_memory_257_holdout.py',
        'qa/memory_quality_257.py', 'qa/test_intelligence_257.py',
        'qa/build_search_257_dataset.py', 'qa/search_benchmark_257.py',
        'qa/build_voice_257_dataset.py', 'qa/voice_quality_257.py',
        'qa/benchmark_performance_257.py', 'qa/archive_reliability_257.py',
        'qa/soak_257.py', 'qa/security_gate_257.py', 'qa/test_security_257.py',
        'qa/test_security_gate_257.py', 'qa/linux_release_257.py',
        'qa/run_hosted_release_257.sh', 'tools/build_kit_257.py',
        'tools/verify_kit_257.py',
        'qa/memory_257/train.jsonl', 'qa/memory_257/dev.jsonl',
        'qa/memory_257/holdout.jsonl', 'qa/memory_257/holdout_manifest.json',
        'qa/memory_257/mandatory_cases.json',
        'qa/search_257/search_corpus.json', 'qa/search_257/search_corpus.sha256',
        'qa/voice_257/manifest.json', 'qa/voice_257/V257-0001.ogg',
        'docs/RELEASE_257_EXECUTIVE_SUMMARY.md', 'docs/RELEASE_257_TECHNICAL_REPORT.md',
        'docs/MEMORY_ROOT_CAUSE_REPORT.md', 'docs/MEMORY_ARCHITECTURE_REPORT.md',
        'docs/MEMORY_DATASET_REPORT.md', 'docs/MEMORY_QUALITY_REPORT.md',
        'docs/MEMORY_FEEDBACK_REPORT.md', 'docs/MEMORY_AB_COMPARISON.md',
        'docs/ARCHIVE_RELIABILITY_REPORT.md', 'docs/PR27_INTEGRATION_REPORT.md',
        'docs/DEEP_SEARCH_REPORT.md', 'docs/SEARCH_BENCHMARK_REPORT.md',
        'docs/VOICE_INTELLIGENCE_REPORT.md', 'docs/VOICE_QA_REPORT.md',
        'docs/SECURITY_REGRESSION_REPORT.md', 'docs/SECURITY_FINDINGS.json',
        'docs/SECURITY_COVERAGE_MATRIX.md', 'docs/PERFORMANCE_REPORT.md',
        'docs/RESOURCE_USAGE_REPORT.md', 'docs/ZERO_COST_REPORT.md',
        'docs/MIGRATION_REPORT.md', 'docs/BACKUP_RESTORE_REPORT.md',
        'docs/ROLLBACK_REPORT.md', 'docs/FULL_QA_REPORT.md',
        'docs/LIVE_QA_PLAN.md', 'docs/DEPLOYMENT_PLAN.md',
        'docs/OWNER_ACTIONS.md', 'docs/RESIDUAL_RISKS.md',
        'docs/USER_ANNOUNCEMENT.md', 'docs/SBOM_257.cdx.json',
    } <= files.keys():
        raise ValueError('Incomplete 2.5.7 release manifest')
    if rc2571 and not {
        'search_relevance_gate.py', 'qa/build_search_2571_dataset.py',
        'qa/search_benchmark_2571.py', 'qa/test_search_2571.py',
        'qa/security_2571_cases.py', 'qa/test_security_2571.py',
        'qa/security_gate_2571.py', 'qa/test_security_gate_2571.py',
        'qa/benchmark_performance_2571.py', 'qa/soak_2571.py', 'qa/flaky_2571.py',
        'qa/linux_release_2571.py', 'qa/run_hosted_release_2571.sh',
        'ops/install_2571.sh', 'ops/migrate_2571.py', 'ops/observe_2571.sh',
        'tools/build_kit_2571.py', 'tools/verify_kit_2571.py',
        'qa/search_2571/dev.json', 'qa/search_2571/calibration.json',
        'qa/search_2571/holdout.json', 'qa/search_2571/manifest.json',
        'docs/RELEASE_2571_EXECUTIVE_SUMMARY.md', 'docs/RELEASE_2571_TECHNICAL_REPORT.md',
        'docs/SEARCH_ROOT_CAUSE_REPORT.md', 'docs/SEARCH_ARCHITECTURE_REPORT.md',
        'docs/SEARCH_CORPUS_REPORT.md', 'docs/SEARCH_QUALITY_REPORT.md',
        'docs/SEARCH_NO_ANSWER_REPORT.md', 'docs/SEARCH_AB_TEST_REPORT.md',
        'docs/SEARCH_ABLATION_REPORT.md', 'docs/SEARCH_PERFORMANCE_REPORT.md',
        'docs/SEARCH_PRIVACY_REPORT.md', 'docs/MEMORY_FALSE_NEGATIVE_REPORT.md',
        'docs/MEMORY_REGRESSION_REPORT.md', 'docs/VOICE_REFERENCE_QA_REPORT.md',
        'docs/VOICE_REAL_ASR_REPORT.md', 'docs/ARCHIVE_REGRESSION_REPORT.md',
        'docs/SECURITY_REGRESSION_REPORT.md', 'docs/SECURITY_GATE_REPORT.md',
        'docs/PERFORMANCE_REPORT.md', 'docs/SOAK_REPORT.md', 'docs/ZERO_COST_REPORT.md',
        'docs/MIGRATION_REPORT.md', 'docs/BACKUP_RESTORE_REPORT.md', 'docs/ROLLBACK_REPORT.md',
        'docs/FULL_QA_REPORT.md', 'docs/FLAKY_REPORT.md', 'docs/CI_EVIDENCE_REPORT.md',
        'docs/STAGING_REPORT.md', 'docs/DEPLOYMENT_REPORT.md', 'docs/LIVE_QA_PLAN.md',
        'docs/OBSERVATION_PLAN.md', 'docs/VPS_HARDENING_READINESS_REPORT.md',
        'docs/RESIDUAL_RISKS_REPORT.md', 'docs/OWNER_ACTIONS.md',
        'docs/USER_ANNOUNCEMENT.md', 'docs/SBOM_2571.cdx.json',
    } <= files.keys():
        raise ValueError('Incomplete 2.5.7.1 release manifest')
    if rc255 and not {'ops/install_255.sh','story_service.py','story_bridge.py','story_schedule.py','morning_wishes.py','morning_briefing.py','ios_icons.json','voice_intelligence.py','qa/audit_context_254.py','archive_media.py','memory_context_v3.py'}<=files.keys():
        raise ValueError('Неполный релиз 2.5.5')
    if rc2551 and not {'ops/install_2551.sh','story_service.py','story_bridge.py','journal_icons.py','journal_transport.py','qa/test_icons_2551.py'}<=files.keys():
        raise ValueError('Неполный релиз 2.5.5.1')
    if rc2552 and not {'story_legal.py','story_bridge.py','story_service.py','journal_broadcast.py',
                       'docs/legal/STORY_INSIGHTS_PRIVACY_POLICY_RU.md',
                       'docs/legal/STORY_INSIGHTS_PERSONAL_DATA_CONSENT_RU.md',
                       'qa/test_legal_2552.py','qa/test_story_notifications_2552.py',
                       'qa/test_broadcast_custom_emoji_2552.py'}<=files.keys():
        raise ValueError('Неполный релиз 2.5.5.2')
    candidate_next=rc2571 or rc257 or rc2562 or rc2561 or rc256 or rc2552 or rc2551 or rc255 or rc254 or 'VERSION = "2.5.3 RC"' in version_source
    if rc254 and not {'ops/install_254.sh','story_service.py','story_bridge.py','qa/audit_context_254.py','archive_media.py','memory_context_v3.py'}<=files.keys():
        raise ValueError('Неполный релиз 2.5.4')
    candidate_252=candidate_next or 'VERSION = "2.5.2 RC"' in version_source
    if candidate_252 or any('VERSION = "'+v+' RC"' in version_source for v in ('2.5.0','2.5.0.1','2.5.0.2','2.5.0.3','2.5.1','2.5.1.1')):
        search_required={'deep_search.py','search_index.py','search_model.py','search_models.json',
                         'search_runtime.py','search_contracts.py','search_providers.py','intelligence_core.py',
                         'requirements-search.lock','ops/migrate_250.py','ops/prepare_rollback_250.py',
                         'ops/deployment_receipt_250.py','ops/search_model_assets.py','ops/check_search_model.py',
                         'ops/baseline_2_4_8.sha256'}
        if not search_required.issubset(files):raise ValueError('Incomplete Deep Search release manifest')
    if 'VERSION = "2.5.0.1 RC"' in version_source:
        if not {'runtime_safety.py','ops/migrate_2501.py','ops/deployment_receipt_2501.py','ops/prepare_rollback_2501.py','ops/baseline_2_5_0.sha256'}.issubset(files):
            raise ValueError('Incomplete emergency release manifest')
    if 'VERSION = "2.5.0.2 RC"' in version_source:
        if not {'ingress_recovery.py','ops/recovery_gate_2502.py','ops/baseline_2_5_0_1.sha256','ops/deployment_receipt_2502.py'}.issubset(files):raise ValueError('Incomplete recovery release')
    if 'VERSION = "2.5.0.3 RC"' in version_source:
        if not {'control_plane.py','runtime_safety.py','ingress_recovery.py','ops/recovery_gate_2503.py','ops/baseline_2_5_0_2.sha256','ops/migrate_2503.py','ops/prepare_rollback_2503.py','ops/deployment_receipt_2503.py'}.issubset(files):raise ValueError('Incomplete V4 recovery release')
    if candidate_252 or 'VERSION = "2.5.1 RC"' in version_source or 'VERSION = "2.5.1.1 RC"' in version_source:
        needed={'morning_briefing.py','deep_search_ui.py','intelligence_context.py','intelligence_router.py','intelligence_runtime.py','intelligence_contracts.py','intelligence_models.json','ops/migrate_251.py','ops/prepare_rollback_251.py','ops/deployment_receipt_251.py','ops/baseline_2_5_0_3.sha256','ops/install_intelligence_251.py','ops/telegram-journal-llm.service'}
        if not needed.issubset(files):raise ValueError('Неполный релиз 2.5.1')
    if candidate_252 or 'VERSION = "2.5.1.1 RC"' in version_source:
        needed={'language_understanding_v4.py','search_relevance_v3.py','search_reranker.py','search_rerankers.json','nlp/v4/conversation-v4.json.gz','nlp/v4/conversation-v4.sha256','nlp/v4/conversation-v4-metadata.json','ops/ci_evidence.py','ops/deployment_runner.py','ops/deployment_status.py','ops/deployment_smoke.py','ops/prepare_rollback_2511.py','ops/baseline_2_5_1.sha256','qa/deployment_smoke_catalog.json'}
        needed.update({'intelligence_compact.py','ops/deployment_checks.py','ops/deployment_receipt_2511.py'})
        if not needed.issubset(files):raise ValueError('Неполный релиз 2.5.1.1')
    if candidate_252 and not {'contact_directory.py','dialogue_state.py','journal_icons.py',
                              'ops/verify_local_release.py','ops/baseline_2_5_1_1.sha256'}.issubset(files):
        raise ValueError('Неполный релиз 2.5.2')
    if candidate_next and not {'voice_normalize.py','ops/baseline_2_5_2.sha256','memory_v5.py','tools/story_insights.py'}<=files.keys():
        raise ValueError('В манифесте 2.5.3 отсутствует нормализация ASR или контрольный baseline')
    files["SHA256SUMS"] = digest(root / "SHA256SUMS")
    return files


def parent_fd(path):
    """Walk directory descriptors without following mutable symlink components."""
    path = path.absolute()
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parent.parts[1:]:
            created = False
            try:
                os.mkdir(part, mode=0o755, dir_fd=fd)
                created = True
            except FileExistsError:
                pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            if created:
                os.fchmod(child, 0o755)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def atomic_copy(source, target):
    fd = parent_fd(target)
    temporary = ".journal-update-" + __import__("secrets").token_hex(12)
    try:
        handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=fd)
        with os.fdopen(handle, "wb") as output, source.open("rb") as original:
            shutil.copyfileobj(original, output)
            output.flush()
            os.fchmod(output.fileno(), 0o644)
            os.fsync(output.fileno())
        os.replace(temporary, target.name, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try:
            os.unlink(temporary, dir_fd=fd)
        except FileNotFoundError:
            pass
        os.close(fd)


def install(source, app, previous):
    if source.resolve() == app.resolve() or app.resolve() in previous.resolve().parents:
        raise ValueError("Staging and rollback must be separate from the application")
    entries = manifest(source)
    previous.mkdir(parents=True, mode=0o700, exist_ok=False)
    descriptor = {}
    # Complete the undo information before replacing any application file.
    for name, installed_hash in entries.items():
        target = safe_path(app, name)
        old_hash = digest(target) if target.exists() else None
        descriptor[name] = {"before": old_hash, "installed": installed_hash}
        if old_hash is not None:
            old = safe_path(previous, name)
            old.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, old)
            old.chmod(0o644)
    descriptor_path = previous / "rollback.json"
    descriptor_path.write_text(json.dumps(descriptor, indent=2))
    for name in entries:
        atomic_copy(safe_path(source, name), safe_path(app, name))


def rollback(app, previous):
    descriptor = json.loads((previous / "rollback.json").read_text())
    # Check the entire undo set first; an invalid backup must not half-restore code.
    for name, info in descriptor.items():
        target = safe_path(app, name)
        if info["before"] is not None:
            if digest(safe_path(previous, name)) != info["before"]:
                raise ValueError("Rollback source checksum mismatch")
        elif target.exists() and digest(target) != info["installed"]:
            raise ValueError("A new release file was modified since installation")
    for name, info in descriptor.items():
        target = safe_path(app, name)
        if info["before"] is None:
            fd = parent_fd(target)
            try:
                try:
                    os.unlink(target.name, dir_fd=fd)
                except FileNotFoundError:
                    pass
            finally:
                os.close(fd)
        else:
            atomic_copy(safe_path(previous, name), target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("validate", "install", "rollback"))
    parser.add_argument("--source", type=Path)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    if args.action == "validate":
        manifest(args.source)
    elif args.action == "install":
        install(args.source, args.app, args.previous)
    else:
        rollback(args.app, args.previous)
    print("Release file operation completed.")
