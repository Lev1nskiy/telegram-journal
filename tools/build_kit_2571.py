"""Build the deterministic Telegram Journal 2.5.7.1 RC release kit.

Requires a clean checkout and an explicit --ci-evidence JSON containing CI
run/artifact IDs bound to the exact commit.  All source bytes come from Git
objects; reports are copied into the kit and hashed in kit SHA256SUMS.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
import zipfile
from zipfile import ZIP_DEFLATED, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools import release_manifest as rm  # noqa: E402

VERSION = "2.5.7.1 RC"
BASELINE = "0774083d7dea492fcc6c256dae2855ca7dc066a4"
REPORTS = (
    "RELEASE_2571_EXECUTIVE_SUMMARY.md",
    "RELEASE_2571_TECHNICAL_REPORT.md",
    "SEARCH_ROOT_CAUSE_REPORT.md",
    "SEARCH_ARCHITECTURE_REPORT.md",
    "SEARCH_CORPUS_REPORT.md",
    "SEARCH_QUALITY_REPORT.md",
    "SEARCH_NO_ANSWER_REPORT.md",
    "SEARCH_AB_TEST_REPORT.md",
    "SEARCH_ABLATION_REPORT.md",
    "SEARCH_PERFORMANCE_REPORT.md",
    "SEARCH_PRIVACY_REPORT.md",
    "MEMORY_FALSE_NEGATIVE_REPORT.md",
    "MEMORY_REGRESSION_REPORT.md",
    "VOICE_REFERENCE_QA_REPORT.md",
    "VOICE_REAL_ASR_REPORT.md",
    "ARCHIVE_REGRESSION_REPORT.md",
    "SECURITY_REGRESSION_REPORT.md",
    "SECURITY_GATE_REPORT.md",
    "PERFORMANCE_REPORT.md",
    "SOAK_REPORT.md",
    "ZERO_COST_REPORT.md",
    "MIGRATION_REPORT.md",
    "BACKUP_RESTORE_REPORT.md",
    "ROLLBACK_REPORT.md",
    "FULL_QA_REPORT.md",
    "FLAKY_REPORT.md",
    "CI_EVIDENCE_REPORT.md",
    "STAGING_REPORT.md",
    "DEPLOYMENT_REPORT.md",
    "LIVE_QA_PLAN.md",
    "OBSERVATION_PLAN.md",
    "VPS_HARDENING_READINESS_REPORT.md",
    "RESIDUAL_RISKS_REPORT.md",
    "OWNER_ACTIONS.md",
    "USER_ANNOUNCEMENT.md",
    "SBOM_2571.cdx.json",
)
REQUIRED_CHECKS = {
    "regression", "memory", "search_quality", "search_ablations",
    "voice_reference", "archive_qa", "lifecycle", "performance", "soak",
    "flaky50", "security_gate_fast", "security_gate_release",
    "security_gate_deep", "security_regression", "security_2571_scenarios",
    "manifest", "backup_restore", "rollback", "migration", "kit_integrity",
}
DEFERRED = {
    "live_qa": "NOT_VERIFIED",
    "story_live": "NOT_VERIFIED",
    "production_root_permissions": "NOT_VERIFIED",
    "systemd_hardening_applied": "NOT_VERIFIED",
    "workspace_sync": "NOT_VERIFIED",
    "voice_real_asr": "NOT_VERIFIED",
    "observation_24h": "NOT_VERIFIED",
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_modes(repo, commit):
    raw = rm.git(repo, "ls-tree", "-rz", "--full-tree", commit)
    modes = {}
    for record in raw.split(b"\0"):
        if not record:
            continue
        header, name = record.split(b"\t", 1)
        mode, kind, oid = header.split()
        modes[name.decode("utf-8")] = mode.decode("ascii")
    return modes


def write_source_zip(repo, commit, destination):
    _, files = rm.tree_files(repo, commit)
    modes = git_modes(repo, commit)
    with zipfile.ZipFile(destination, "w", compression=ZIP_DEFLATED, compresslevel=9) as bundle:
        for name in sorted(files):
            data = files[name]
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = (0o100755 if modes.get(name) == "100755" else 0o100644) << 16
            info.flag_bits |= 0x800  # UTF-8 names
            bundle.writestr(info, data)
        bundle.comment = commit.encode("ascii")
    return files


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ci-evidence", type=Path, required=True)
    parser.add_argument("--baseline", default=BASELINE)
    parser.add_argument("--skip-clean-check", action="store_true")
    args = parser.parse_args(argv)
    root = ROOT
    commit = rm.git(root, "rev-parse", "HEAD").decode().strip()
    dirty = rm.git(root, "status", "--porcelain", "--untracked-files=no").decode().strip()
    if dirty and not args.skip_clean_check:
        raise SystemExit("COMMIT_CHANGES_BEFORE_PACKAGING")
    if args.output.exists():
        raise SystemExit("OUTPUT_ALREADY_EXISTS")
    if not (args.output.resolve().parent).exists():
        args.output.mkdir(parents=True)
    ci = json.loads(args.ci_evidence.read_text(encoding="utf-8"))
    if ci.get("commit") != commit:
        raise SystemExit("CI_EVIDENCE_COMMIT_MISMATCH")
    for name in REPORTS:
        if not (root / "docs" / name).is_file():
            raise SystemExit("MISSING_REPORT:" + name)
    args.output.mkdir(parents=True, exist_ok=True)
    reports_dir = args.output / "reports"
    reports_dir.mkdir()
    report_hashes = {}
    for name in REPORTS:
        target = reports_dir / name
        target.write_bytes((root / "docs" / name).read_bytes())
        report_hashes[name] = sha256(target.read_bytes())

    source_zip = args.output / "source.zip"
    write_source_zip(root, commit, source_zip)
    source_hash = sha256(source_zip.read_bytes())
    manifest_report = rm.verify(root, commit, root, True)
    manifest_bytes = (json.dumps(manifest_report, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    (args.output / "manifest.json").write_bytes(manifest_bytes)
    manifest_file_hash = sha256(manifest_bytes)

    checks = ci.get("checks") or {}
    missing_checks = sorted(REQUIRED_CHECKS - set(checks))
    if missing_checks:
        raise SystemExit("MISSING_CI_CHECKS:" + ",".join(missing_checks))
    if any(checks[name] != "PASS" for name in REQUIRED_CHECKS):
        raise SystemExit("CI_CHECK_NOT_PASS")
    deferred = dict(DEFERRED)
    evidence = {
        "format": 2,
        "version": VERSION,
        "commit": commit,
        "baseline": args.baseline,
        "working_release_sha": "a805021fcb98281419248769ed8a89caee4761cc",
        "generated_at": int(time.time()),
        "production_modified": False,
        "checks": checks,
        "deferred_noncritical": sorted(deferred),
        "deferred": deferred,
        "manifest_sha256": manifest_report["manifest_sha256"],
        "manifest_file_sha256": manifest_file_hash,
        "source_sha256": source_hash,
        "tree": manifest_report["tree"],
        "entries": manifest_report["entries"],
        "reports": report_hashes,
        "ci": ci,
        "kit_files": {},
    }

    review = {
        "format": 2,
        "version": VERSION,
        "commit": commit,
        "baseline": args.baseline,
        "working_release_sha": "a805021fcb98281419248769ed8a89caee4761cc",
        "readiness": "READY_TO_DEPLOY",
        "status": "READY_TO_DEPLOY_TECHNICAL_KIT",
        "working_release_sha": "a805021fcb98281419248769ed8a89caee4761cc",
        "owner_approval": "PENDING",
        "deployment": "NOT_DEPLOYED",
        "production_modified": False,
        "deployment_verified_created": False,
        "live_qa": "NOT_VERIFIED",
        "story_live": "NOT_VERIFIED",
        "production_root_permissions": "NOT_VERIFIED",
        "systemd_hardening_applied": False,
        "workspace_sync": "NOT_VERIFIED",
        "deferred_noncritical": sorted(deferred),
        "conditions": [
            "Отдельное разрешение владельца на точный финальный SHA и запуск установки.",
            "Штатный backup и rollback-каталог создаются устанавливающим сценарием до остановки службы.",
            "Live QA по LIVE_QA_PLAN.md выполняет владелец после установки; до его завершения статус production — INSTALLED_PENDING_LIVE_QA и DEPLOYMENT_VERIFIED не создаётся.",
            "Реальное 24-часовое наблюдение и полный Groq ASR Live QA остаются NOT_VERIFIED до фактического выполнения; reference-transcript голосовой QA PASS не подменяет реальный ASR.",
            "Применение systemd hardening drop-in и обновлений Ubuntu — отдельным решением владельца после репетиции; staging проверен без изменения production.",
        ],
        "checks": checks,
        "manifest_sha256": manifest_report["manifest_sha256"],
        "source_sha256": source_hash,
    }
    review_bytes = (json.dumps(review, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    (args.output / "review.json").write_bytes(review_bytes)
    evidence["kit_files"]["review.json"] = sha256(review_bytes)
    evidence["kit_files"]["manifest.json"] = manifest_file_hash
    evidence["kit_files"]["source.zip"] = source_hash

    verifier_source = (root / "tools" / "verify_kit_2571.py").read_bytes()
    (args.output / "verify_kit.py").write_bytes(verifier_source)
    evidence["kit_files"]["verify_kit.py"] = sha256(verifier_source)
    install_note = (
        "# Telegram Journal 2.5.7.1 RC — установка и откат\n\n"
        f"Точный SHA: `{commit}`. Комплект проверяется `python3 verify_kit.py` и "
        "`sha256sum --strict -c SHA256SUMS`.\n\n"
        "Stage: `/opt/telegram-journal-releases/2.5.7.1` (root-owned, распакованный source.zip).\n\n"
        "Поддерживаются оба пути обновления: `2.5.6.2 RC → 2.5.7.1 RC` и `2.5.7 RC → 2.5.7.1 RC`. "
        "Установщик сам определяет фактический manifest предыдущей версии и привязывает rollback к нему.\n\n"
        "Установка после отдельного разрешения владельца (пароль sudo вводится владельцем в терминале):\n\n"
        "```bash\nsudo /bin/bash /opt/telegram-journal-releases/2.5.7.1/ops/install_2571.sh install\n```\n\n"
        "Сценарий сам читает публичный age recipient из `/etc/journal-backup.recipient`, создаёт и проверяет "
        "зашифрованный backup до остановки службы, проверяет manifest/миграцию 2.5.7.1 (дважды), "
        "health/recovery/SQLite/Vault/queues/smoke/стабильность, автоматически откатывает код при критической ошибке "
        "и не перезаписывает installed.json. Drop-in `zzz-zz-2.5.7.1.conf` обновляет Description до 2.5.7.1 RC.\n\n"
        "Откат кода: используйте `RC2571_ROLLBACK_DIR` из вывода установки:\n\n"
        "```bash\nsudo /bin/bash /opt/telegram-journal-releases/2.5.7.1/ops/install_2571.sh rollback <RC2571_ROLLBACK_DIR>\n```\n\n"
        "После установки статус: `INSTALLED_PENDING_LIVE_QA`; `DEPLOYMENT_VERIFIED` не создаётся до Live QA и решения владельца.\n"
    )
    (args.output / "INSTALL.md").write_bytes(install_note.encode("utf-8"))
    evidence["kit_files"]["INSTALL.md"] = sha256(install_note.encode("utf-8"))
    rollback_note = (
        "# Telegram Journal 2.5.7.1 RC — откат\n\n"
        f"Точный SHA: `{commit}`. Production baseline: `{BASELINE}` (2.5.6.2 RC); рабочая версия-источник: "
        "`a805021fcb98281419248769ed8a89caee4761cc` (2.5.7 RC).\n\n"
        "1. При критическом сбое во время `ops/install_2571.sh install` автоматический `restore` останавливает службу, "
        "возвращает прежний код из `RC2571_ROLLBACK_DIR/code`, проверяет manifest фактической предыдущей версии "
        "(2.5.6.2 или 2.5.7), удаляет новый drop-in, проверяет Health/Recovery и печатает `RC2571_ROLLED_BACK`.\n"
        "2. Плановый откат кода: сначала отзовите сеансы Story Insights в Telegram (или завершите их через «Устройства» при аварии), "
        "затем выполните `sudo /bin/bash /opt/telegram-journal-releases/2.5.7.1/ops/install_2571.sh rollback <RC2571_ROLLBACK_DIR>`.\n"
        "3. Откат кода сохраняет текущие базы, архив, задачи, настройки и feedback-записи; полное восстановление старого снимка — отдельная операция.\n"
        "4. `installed.json` не перезаписывается установщиком; неоднозначные доставки (`SENDING`/`UNKNOWN`) блокируют rollback до разбора.\n"
        "5. После отката проверьте: `systemctl is-active telegram-journal.service`, `NRestarts=0`, Health `HEALTHY/READY`, "
        "пустые reasons, отсутствие ошибок в журнале, `PRAGMA quick_check` SQLite и целостность Vault.\n"
    )
    (args.output / "ROLLBACK.md").write_bytes(rollback_note.encode("utf-8"))
    evidence["kit_files"]["ROLLBACK.md"] = sha256(rollback_note.encode("utf-8"))
    announcement = (root / "docs" / "USER_ANNOUNCEMENT.md").read_bytes()
    (args.output / "USER_ANNOUNCEMENT.md").write_bytes(announcement)
    evidence["kit_files"]["USER_ANNOUNCEMENT.md"] = sha256(announcement)

    evidence_bytes = (json.dumps(evidence, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    (args.output / "evidence.json").write_bytes(evidence_bytes)
    lines = []
    for path in sorted(args.output.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS":
            name = path.relative_to(args.output).as_posix()
            lines.append(f"{sha256(path.read_bytes())}  {name}\n")
    (args.output / "SHA256SUMS").write_bytes("".join(lines).encode("utf-8"))
    print(json.dumps({"output": str(args.output), "commit": commit, "source_sha256": source_hash,
                      "manifest_sha256": manifest_report["manifest_sha256"], "files": len(lines)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
