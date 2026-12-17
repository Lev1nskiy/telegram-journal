"""Build the deterministic Telegram Journal 2.5.6.2 RC security release kit.

Requires a clean checkout and an explicit --ci-evidence JSON containing CI
run/artifact IDs bound to the exact commit.  All source bytes come from Git
objects; reports are copied into the kit and hashed in kit SHA256SUMS.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import zipfile
from zipfile import ZIP_DEFLATED, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.release_manifest import tree_files, verify

VERSION = "2.5.6.2 RC"
BASELINE = "aaeae82b03f7459d23830505e24dd7257c3af161"
REPORTS = (
    "SECURITY_PHASE2_AUDIT_REPORT.md",
    "SECURITY_PHASE2_EXECUTIVE_SUMMARY.md",
    "SECURITY_PHASE2_FINDINGS.json",
    "SECURITY_PHASE2_REMEDIATION_REPORT.md",
    "SECURITY_PHASE2_QA_REPORT.md",
    "SECURITY_PHASE2_COVERAGE_MATRIX.md",
    "SECURITY_PHASE2_BANDIT_TRIAGE.md",
    "SECURITY_PHASE2_BANDIT_TRIAGE.json",
    "SECURITY_PHASE2_INFRASTRUCTURE_REPORT.md",
    "SECURITY_PHASE2_SYSTEMD_REPORT.md",
    "SECURITY_PHASE2_PERFORMANCE_REPORT.md",
    "SECURITY_PHASE2_FLAKY_TEST_REPORT.md",
    "SECURITY_PHASE2_PRIVACY_REPORT.md",
    "SECURITY_PHASE2_COST_ZERO_REPORT.md",
    "SECURITY_PHASE2_RESIDUAL_RISKS.md",
    "SECURITY_PHASE2_DEPLOYMENT_PLAN.md",
    "SECURITY_PHASE2_ROLLBACK_PLAN.md",
    "SECURITY_PHASE2_OWNER_ACTIONS.md",
    "SECURITY_PHASE2_USER_ANNOUNCEMENT.md",
    "SECURITY_PHASE2_LIVE_QA.md",
    "SBOM_2562.cdx.json",
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_modes(repo, commit):
    raw = subprocess.check_output(["git", "-C", str(repo), "ls-tree", "-rz", "--full-tree", commit])
    modes = {}
    for record in raw.split(b"\0"):
        if not record:
            continue
        header, name = record.split(b"\t", 1)
        mode, kind, oid = header.split()
        modes[name.decode("utf-8")] = mode.decode("ascii")
    return modes


def write_source_zip(repo, commit, destination):
    _, files = tree_files(repo, commit)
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
    commit = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    dirty = subprocess.check_output(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"], text=True).strip()
    if dirty and not args.skip_clean_check:
        raise SystemExit("COMMIT_CHANGES_BEFORE_PACKAGING")
    if args.output.exists():
        raise SystemExit("OUTPUT_ALREADY_EXISTS")
    ci = json.loads(args.ci_evidence.read_text(encoding="utf-8"))
    if ci.get("commit") != commit:
        raise SystemExit("CI_EVIDENCE_COMMIT_MISMATCH")
    for name in REPORTS:
        if not (root / "docs" / name).is_file():
            raise SystemExit("MISSING_REPORT:" + name)
    args.output.mkdir(parents=True)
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
    manifest_report = verify(root, commit, root, True)
    manifest_bytes = (json.dumps(manifest_report, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    (args.output / "manifest.json").write_bytes(manifest_bytes)
    manifest_file_hash = sha256(manifest_bytes)

    checks = ci.get("checks") or {}
    required = {
        "regression", "memory", "lifecycle", "manifest", "security_gate",
        "security_regression", "account_isolation", "backup_restore",
        "rollback", "migration", "performance", "flaky30", "kit_integrity",
    }
    missing_checks = sorted(required - set(checks))
    if missing_checks:
        raise SystemExit("MISSING_CI_CHECKS:" + ",".join(missing_checks))
    if any(checks[name] != "PASS" for name in required):
        raise SystemExit("CI_CHECK_NOT_PASS")
    deferred = {name: "NOT_VERIFIED" for name in ("live_qa", "story_live", "production_root_permissions", "systemd_hardening_applied")}
    evidence = {
        "format": 2,
        "version": VERSION,
        "commit": commit,
        "baseline": args.baseline,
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
        "readiness": "READY_TO_DEPLOY",
        "status": "READY_TO_DEPLOY_TECHNICAL_KIT",
        "owner_approval": "PENDING",
        "deployment": "NOT_DEPLOYED",
        "production_modified": False,
        "deployment_verified_created": False,
        "live_qa": "NOT_VERIFIED",
        "story_live": "NOT_VERIFIED",
        "production_root_permissions": "NOT_VERIFIED",
        "systemd_hardening_applied": False,
        "deferred_noncritical": sorted(deferred),
        "conditions": [
            "Отдельное разрешение владельца на точный финальный SHA и запуск установки.",
            "Штатный backup и rollback-каталог создаются устанавливающим сценарием до остановки службы.",
            "Live QA V01–V08 и TMSC-1..6 выполняет владелец после установки; до его завершения статус production — INSTALLED_PENDING_LIVE_QA и DEPLOYMENT_VERIFIED не создаётся.",
            "Применение systemd hardening drop-in и обновлений Ubuntu — отдельным решением владельца после репетиции.",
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

    # Standalone kit verifier template (embedded in the kit; stdlib only).
    verifier_source = (root / "tools" / "verify_kit_2562.py").read_bytes()
    (args.output / "verify_kit.py").write_bytes(verifier_source)
    evidence["kit_files"]["verify_kit.py"] = sha256(verifier_source)
    # Convenience install/rollback notes (actual script is inside source.zip).
    install_note = (
        "# Telegram Journal 2.5.6.2 RC — установка и откат\n\n"
        f"Точный SHA: `{commit}`. Комплект проверяется `python3 verify_kit.py` и "
        "`sha256sum --strict -c SHA256SUMS`.\n\n"
        "Stage: `/opt/telegram-journal-releases/2.5.6.2` (root-owned, распакованный source.zip).\n\n"
        "Установка после отдельного разрешения владельца (пароль sudo вводится владельцем в терминале):\n\n"
        "```bash\nsudo /bin/bash /opt/telegram-journal-releases/2.5.6.2/ops/install_2562.sh install\n```\n\n"
        "Сценарий сам читает публичный age recipient из `/etc/journal-backup.recipient`, создаёт и проверяет "
        "зашифрованный backup до остановки службы, проверяет manifest/миграцию (дважды), health/recovery/SQLite/Vault/queues/smoke, "
        "автоматически откатывает код при критической ошибке и не перезаписывает installed.json.\n\n"
        "Откат кода: используйте `RC2562_ROLLBACK_DIR` из вывода установки:\n\n"
        "```bash\nsudo /bin/bash /opt/telegram-journal-releases/2.5.6.2/ops/install_2562.sh rollback <RC2562_ROLLBACK_DIR>\n```\n\n"
        "После установки статус: `INSTALLED_PENDING_LIVE_QA`; `DEPLOYMENT_VERIFIED` не создаётся до Live QA и решения владельца.\n"
    )
    (args.output / "INSTALL.md").write_text(install_note, encoding="utf-8")
    evidence["kit_files"]["INSTALL.md"] = sha256(install_note.encode("utf-8"))
    announcement = (root / "docs" / "SECURITY_PHASE2_USER_ANNOUNCEMENT.md").read_bytes()
    (args.output / "USER_ANNOUNCEMENT.md").write_bytes(announcement)
    evidence["kit_files"]["USER_ANNOUNCEMENT.md"] = sha256(announcement)

    evidence_bytes = (json.dumps(evidence, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    (args.output / "evidence.json").write_bytes(evidence_bytes)
    # SHA256SUMS covers every kit file except SHA256SUMS itself.
    lines = []
    for path in sorted(args.output.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS":
            name = path.relative_to(args.output).as_posix()
            lines.append(f"{sha256(path.read_bytes())}  {name}\n")
    (args.output / "SHA256SUMS").write_text("".join(lines), encoding="utf-8")
    print(json.dumps({"output": str(args.output), "commit": commit, "source_sha256": source_hash,
                      "manifest_sha256": manifest_report["manifest_sha256"], "files": len(lines)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
