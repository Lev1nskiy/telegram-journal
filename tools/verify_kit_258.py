#!/usr/bin/env python3
"""Offline verifier for the Telegram Journal 2.5.8 RC release kit.

Standalone (Python stdlib only).  Does not execute kit code, does not contact
the network and does not treat review.json as owner approval.  It verifies kit
SHA256SUMS, source.zip comment/contents/internal manifest, evidence/report
hashes, required gates PASS, CI run/artifact binding and deferred statuses.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import zipfile

REQUIRED_FILES = {
    "stage.py", "source.zip", "manifest.json", "evidence.json", "review.json",
    "verify_kit.py", "SHA256SUMS", "INSTALL.md", "ROLLBACK.md",
    "USER_ANNOUNCEMENT.md",
}
REQUIRED_CHECKS = {
    "regression", "memory", "search_quality", "search_ablations",
    "voice_reference", "archive_qa", "lifecycle", "performance", "soak",
    "flaky50", "security_gate_fast", "security_gate_release",
    "security_gate_deep", "security_regression", "security_2571_scenarios",
    "manifest", "backup_restore", "rollback", "migration", "kit_integrity", "interface_load",
}
REPORTS = (
    "RELEASE_NOTES_258.md",
    "CHANGELOG_258.md",
    "ARCHITECTURE_258.md",
    "INTEGRATION_REPORT_258.md",
    "UI_INVENTORY_258.md",
    "EMOJI_COMPATIBILITY_258.md",
    "BROADCAST_258.md",
    "MIGRATION_258.md",
    "QA_REPORT_258.md",
    "DEPLOYMENT_258.md",
    "ROLLBACK_258.md",
    "LIVE_QA_258.md",
    "RELEASE_READINESS_258.md",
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
SECRET_PATTERNS = (
    re.compile(r"(?<![0-9A-Za-z_-])[0-9]{8,10}:[A-Za-z0-9_-]{30,}(?![0-9A-Za-z_-])"),
    re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    re.compile(r"AGE-SECRET-KEY-1[0-9A-Z]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
)


class Invalid(ValueError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_path(name: str) -> str:
    path = PurePosixPath(name)
    if (not name or path.is_absolute() or path.as_posix() != name or ".." in path.parts
            or any(ch in name for ch in "\\:\r\n\0")):
        raise Invalid("UNSAFE_PATH:" + name[:120])
    return name


def parse_manifest(data: bytes) -> dict:
    entries = {}
    for line in data.decode("utf-8").splitlines():
        if not line:
            continue
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match:
            raise Invalid("MALFORMED_SHA256SUMS")
        name = safe_path(match.group(2))
        if name in entries:
            raise Invalid("DUPLICATE_SHA256SUMS")
        entries[name] = match.group(1)
    return entries


def verify_kit(kit: Path):
    kit = kit.resolve()
    if not (kit / "SHA256SUMS").is_file():
        raise Invalid("MISSING_KIT_SHA256SUMS")
    entries = parse_manifest((kit / "SHA256SUMS").read_bytes())
    if not (REQUIRED_FILES - {"SHA256SUMS"}) <= set(entries):
        raise Invalid("INCOMPLETE_KIT_FILES")
    actual = set()
    for path in kit.rglob("*"):
        if path.is_symlink():
            raise Invalid("KIT_SYMLINK")
        if path.is_file():
            name = path.relative_to(kit).as_posix()
            if name != "SHA256SUMS":
                actual.add(name)
    if actual != set(entries):
        raise Invalid("KIT_EXTRA_OR_MISSING_FILES")
    for name, expected in entries.items():
        if sha256((kit / name).read_bytes()) != expected:
            raise Invalid("KIT_HASH_MISMATCH:" + name)
    # No secrets in any text kit file.
    for name in entries:
        if name.endswith((".zip",)):
            continue
        text = (kit / name).read_text(encoding="utf-8", errors="ignore")
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                raise Invalid("POSSIBLE_SECRET_IN_KIT:" + name)
    evidence = json.loads((kit / "evidence.json").read_text(encoding="utf-8"))
    review = json.loads((kit / "review.json").read_text(encoding="utf-8"))
    manifest = json.loads((kit / "manifest.json").read_text(encoding="utf-8"))
    commit = evidence.get("commit")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise Invalid("INVALID_COMMIT")
    if review.get("commit") != commit or manifest.get("result") != "PASS":
        raise Invalid("COMMIT_OR_MANIFEST_MISMATCH")
    if evidence.get("version") != "2.5.8 RC" or review.get("version") != "2.5.8 RC":
        raise Invalid("VERSION_MISMATCH")
    if evidence.get("baseline") != "45c3d5bffafaefbee632fb11efbd954a876c46f3":
        raise Invalid("BASELINE_MISMATCH")
    if evidence.get("manifest_sha256") != manifest.get("manifest_sha256"):
        raise Invalid("MANIFEST_HASH_MISMATCH")
    checks = evidence.get("checks", {})
    if not REQUIRED_CHECKS <= set(checks) or any(checks[name] != "PASS" for name in REQUIRED_CHECKS):
        raise Invalid("REQUIRED_CHECKS_NOT_PASS")
    deferred = evidence.get("deferred", {})
    if not deferred or any(value != "NOT_VERIFIED" for value in deferred.values()):
        raise Invalid("DEFERRED_STATUS_INVALID")
    for key in ("live_qa", "story_live", "production_root_permissions", "voice_real_asr"):
        if deferred.get(key) != "NOT_VERIFIED":
            raise Invalid("DEFERRED_REQUIRED_STATUS_MISSING:" + key)
    if review.get("owner_approval") != "PENDING" or review.get("deployment") != "NOT_DEPLOYED":
        raise Invalid("KIT_MUST_NOT_SELF_APPROVE")
    if review.get("readiness") != "READY_TO_DEPLOY" or review.get("deployment_verified_created") is not False:
        raise Invalid("REVIEW_STATUS_INVALID")
    if evidence.get("production_modified") is not False or review.get("production_modified") is not False:
        raise Invalid("PRODUCTION_MODIFIED_FLAG_INVALID")
    ci = evidence.get("ci")
    if not isinstance(ci, dict) or ci.get("commit") != commit:
        raise Invalid("CI_COMMIT_BINDING_MISMATCH")
    runs = ci.get("runs")
    if not isinstance(runs, list) or not runs:
        raise Invalid("CI_RUNS_MISSING")
    for run in runs:
        if not isinstance(run, dict):
            raise Invalid("CI_RUN_INVALID")
        if run.get("head_sha") != commit or run.get("conclusion") != "success":
            raise Invalid("CI_RUN_NOT_SUCCESSFUL_OR_WRONG_SHA")
        if not run.get("run_id") or not run.get("workflow") or not run.get("artifacts"):
            raise Invalid("CI_RUN_ARTIFACT_BINDING_INCOMPLETE")
    if evidence.get("source_sha256") != sha256((kit / "source.zip").read_bytes()):
        raise Invalid("SOURCE_HASH_MISMATCH")
    report_hashes = evidence.get("reports", {})
    if set(report_hashes) != set(REPORTS):
        raise Invalid("REPORT_SET_MISMATCH")
    for name in REPORTS:
        path = kit / "reports" / safe_path(name)
        if not path.is_file() or sha256(path.read_bytes()) != report_hashes[name]:
            raise Invalid("REPORT_HASH_MISMATCH:" + name)
    for name in ("review.json", "manifest.json", "source.zip", "verify_kit.py",
                 "INSTALL.md", "ROLLBACK.md", "USER_ANNOUNCEMENT.md"):
        if name not in evidence.get("kit_files", {}):
            raise Invalid("KIT_FILE_HASH_MISSING:" + name)
    for name, expected in evidence.get("kit_files", {}).items():
        path = kit / safe_path(name)
        if not path.is_file() or sha256(path.read_bytes()) != expected:
            raise Invalid("KIT_FILE_HASH_MISMATCH:" + name)
    # Source archive: comment=commit, safe entries, internal manifest matches.
    with zipfile.ZipFile(kit / "source.zip") as bundle:
        if bundle.comment.decode("ascii", "replace") != commit:
            raise Invalid("ARCHIVE_COMMENT_MISMATCH")
        files = {}
        for info in bundle.infolist():
            name = safe_path(info.filename)
            if name in files or stat.S_ISLNK(info.external_attr >> 16):
                raise Invalid("ARCHIVE_DUPLICATE_OR_SYMLINK")
            if info.is_dir():
                raise Invalid("ARCHIVE_DIRECTORY_ENTRY")
            files[name] = bundle.read(info)
        if "SHA256SUMS" not in files:
            raise Invalid("ARCHIVE_MISSING_MANIFEST")
        if files.get("tools/stage_258.py")!=(kit/"stage.py").read_bytes():
            raise Invalid("STAGE_MISMATCH")
        internal = parse_manifest(files["SHA256SUMS"])
        if sha256(files["SHA256SUMS"]) != evidence.get("manifest_sha256"):
            raise Invalid("ARCHIVE_MANIFEST_HASH_MISMATCH")
        for name, expected in internal.items():
            if name not in files or sha256(files[name]) != expected:
                raise Invalid("ARCHIVE_BLOB_MISMATCH:" + name)
        for name in REPORTS:
            if "docs/" + name not in files:
                raise Invalid("ARCHIVE_MISSING_REPORT:" + name)
        # Scan textual repository files for obvious secrets.
        for name, data in files.items():
            if name.endswith((".gz", ".ogg", ".png", ".jpg", ".pdf", ".zip", ".onnx", ".pyc")):
                continue
            text = data.decode("utf-8", errors="ignore")
            for pattern in SECRET_PATTERNS:
                if pattern.search(text):
                    raise Invalid("POSSIBLE_SECRET_IN_ARCHIVE:" + name)
    return {
        "result": "PASS",
        "kit": str(kit),
        "commit": commit,
        "version": evidence["version"],
        "kit_files": len(entries),
        "archive_entries": len(files),
        "checks": checks,
        "deferred": deferred,
        "owner_approval": review.get("owner_approval"),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args(argv)
    try:
        report = verify_kit(args.kit)
    except (Invalid, OSError, KeyError, ValueError, json.JSONDecodeError, zipfile.BadZipFile) as error:
        report = {"result": "FAIL", "error": str(error)}
        print(json.dumps(report, ensure_ascii=False))
        return 1
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
