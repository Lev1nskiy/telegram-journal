"""Free Security Gate 2.0 for Telegram Journal 2.5.7+.

Levels:
  fast    - Phase I/II gates plus 2.5.7 static policy checks for new NLP,
            search, feedback, context, voice and archive diagnostics code.
  release - fast + SBOM 2.5.7, Phase II triage, exact manifest/archive and
            presence of all 2.5.7 release reports.
  deep    - release + Phase I/II/2.5.7 coverage inventory and findings register.

Uses only the Python standard library and works offline.  CI complements it
with pip-audit, unit/regression/memory/lifecycle runs and Bandit.
"""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from qa import security_gate_2561 as gate1
from qa import security_gate_2562 as gate2

REPORTS_257 = (
    "RELEASE_257_EXECUTIVE_SUMMARY.md",
    "RELEASE_257_TECHNICAL_REPORT.md",
    "MEMORY_ROOT_CAUSE_REPORT.md",
    "MEMORY_ARCHITECTURE_REPORT.md",
    "MEMORY_DATASET_REPORT.md",
    "MEMORY_QUALITY_REPORT.md",
    "MEMORY_FEEDBACK_REPORT.md",
    "MEMORY_AB_COMPARISON.md",
    "ARCHIVE_RELIABILITY_REPORT.md",
    "PR27_INTEGRATION_REPORT.md",
    "DEEP_SEARCH_REPORT.md",
    "SEARCH_BENCHMARK_REPORT.md",
    "VOICE_INTELLIGENCE_REPORT.md",
    "VOICE_QA_REPORT.md",
    "SECURITY_REGRESSION_REPORT.md",
    "SECURITY_FINDINGS.json",
    "SECURITY_COVERAGE_MATRIX.md",
    "PERFORMANCE_REPORT.md",
    "RESOURCE_USAGE_REPORT.md",
    "ZERO_COST_REPORT.md",
    "MIGRATION_REPORT.md",
    "BACKUP_RESTORE_REPORT.md",
    "ROLLBACK_REPORT.md",
    "FULL_QA_REPORT.md",
    "LIVE_QA_PLAN.md",
    "DEPLOYMENT_PLAN.md",
    "OWNER_ACTIONS.md",
    "RESIDUAL_RISKS.md",
    "USER_ANNOUNCEMENT.md",
    "SBOM_257.cdx.json",
)

NEW_CODE = (
    "memory_intent_v2.py",
    "memory_typo.py",
    "search_intent.py",
    "qa/test_intelligence_257.py",
    "qa/test_security_257.py",
    "qa/test_security_gate_257.py",
    "qa/archive_reliability_257.py",
    "qa/soak_257.py",
    "qa/security_gate_257.py",
    "qa/linux_release_257.py",
    "qa/run_hosted_release_257.sh",
    "ops/install_257.sh",
    "ops/migrate_257.py",
    "ops/baseline_2_5_6_2.sha256",
    "tools/build_kit_257.py",
    "tools/verify_kit_257.py",
    ".github/workflows/rc257.yml",
    ".github/workflows/security-gate-257.yml",
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _ast_imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imports = set()
    calls = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                calls.add(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                calls.add(node.func.attr)
    return imports, calls


def check_257_static(root):
    findings = []
    for name in NEW_CODE:
        if not (root / name).is_file():
            findings.append(f"missing 2.5.7 required file: {name}")
    workflow_dir = root / ".github" / "workflows"
    for name in ("rc257.yml", "security-gate-257.yml"):
        path = workflow_dir / name
        if not path.is_file():
            findings.append(f"missing required workflow: {name}")
            continue
        text = path.read_text(encoding="utf-8")
        if "opencode/2.5.7" not in text:
            findings.append(f"{name} does not watch opencode/2.5.7")
    # Pure decision helpers must stay network/logging/file-free.
    for name in ("memory_intent_v2.py", "memory_typo.py", "search_intent.py"):
        path = root / name
        if not path.is_file():
            continue
        imports, calls = _ast_imports(path)
        forbidden = {"logging", "socket", "requests", "httpx", "urllib", "subprocess",
                     "sqlite3", "pickle", "yaml", "os"}
        bad = sorted(forbidden & imports)
        if bad:
            findings.append(f"{name}: forbidden imports {bad}")
        if "print" in calls:
            findings.append(f"{name}: print() is forbidden in pure inference module")
        if "open" in calls:
            findings.append(f"{name}: direct file open() is forbidden")
    # Feedback must retain only a hash and scope, never plaintext body fields.
    tasks_text = (root / "memory_tasks.py").read_text(encoding="utf-8")
    for token in ("def feedback_blocked", "FEEDBACK_FALSE_POSITIVE", "body_key",
                  'data.get("owner") == owner', 'data.get("chat") == chat',
                  'data.get("cid") == cid', 'data.get("body_key") == key',
                  "feedback_blocked_similar"):
        if token not in tasks_text:
            findings.append(f"memory_tasks.py missing privacy guard: {token}")
    intent_text = (root / "memory_intent_v2.py").read_text(encoding="utf-8") if (root / "memory_intent_v2.py").is_file() else ""
    if "hashlib.sha256" not in intent_text or "body_key" in intent_text:
        findings.append("memory_intent_v2 feedback signature must be a SHA-256 helper only")
    # Search must keep access filters in both providers and bounded intent helper.
    providers = (root / "search_providers.py").read_text(encoding="utf-8")
    for token in ("allowed_scope(scope)", "matches(source,query)", "allowed(query.owner,query.filters.chat)",
                  "from search_intent import rank_query"):
        if token not in providers:
            findings.append(f"search_providers.py access/intent invariant missing: {token}")
    intent = (root / "search_intent.py").read_text(encoding="utf-8") if (root / "search_intent.py").is_file() else ""
    for token in ("def content_terms", "result[:16]", "DamerauLevenshtein"):
        if token not in intent:
            findings.append(f"search_intent.py bounded matching invariant missing: {token}")
    # PR27 archive consent/status/limits invariants.
    archive_text = "\n".join((root / name).read_text(encoding="utf-8")
                             for name in ("dialog_archive.py", "journal_access.py", "journal_accounts.py")
                             if (root / name).is_file())
    for token in ("since_cid", "since_message_id", "status_state", "ja_dialog_skips",
                  "ja_limit_state", "connection_status"):
        if token not in archive_text:
            findings.append(f"archive PR27 invariant missing: {token}")
    # Context/voice regression invariants.
    context = (root / "memory_context_v3.py").read_text(encoding="utf-8")
    if "CANCEL_TASK" not in context or "exclusion(text)" not in context:
        findings.append("memory_context_v3.py lost hard exclusion or cancel handling")
    voice = "\n".join((root / name).read_text(encoding="utf-8")
                      for name in ("voice_asr.py", "voice_availability.py", "voice_runtime.py")
                      if (root / name).is_file())
    for token in ("VoiceCircuitBreaker", "effective_limits", "ATTESTATION_REQUIRED", "PRIVACY_BLOCKED"):
        if token not in voice:
            findings.append(f"voice safety invariant missing: {token}")
    # No nosec/Bandit suppression markers in new runtime helpers.
    for name in ("memory_intent_v2.py", "memory_typo.py", "search_intent.py"):
        path = root / name
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="ignore")
            if "# nosec" in text or "nosec" in text.lower():
                findings.append(f"{name}: nosec suppression is forbidden")
    return findings


def check_sbom_257(root):
    findings = []
    path = root / "docs" / "SBOM_257.cdx.json"
    if not path.is_file():
        return ["missing docs/SBOM_257.cdx.json"]
    try:
        data = read_json(path)
    except Exception as error:
        return [f"invalid SBOM_257 JSON: {error}"]
    if data.get("bomFormat") != "CycloneDX" or not str(data.get("specVersion", "")).startswith("1."):
        findings.append("SBOM_257 is not CycloneDX 1.x")
    components = data.get("components")
    if not isinstance(components, list) or len(components) < 40:
        findings.append("SBOM_257 components missing or too few")
    names = []
    for index, component in enumerate(components or []):
        if not isinstance(component, dict) or not component.get("name") or not component.get("version") or not component.get("type"):
            findings.append(f"SBOM_257 component {index} incomplete")
        else:
            names.append(component.get("name"))
    if not any("multilingual-e5-small" in str(name).lower() for name in names):
        findings.append("SBOM_257 must record the local E5 model provenance")
    if data.get("metadata", {}).get("component", {}).get("version") != "2.5.7 RC":
        findings.append("SBOM_257 metadata root version is not 2.5.7 RC")
    return findings


def check_257_reports(root):
    findings = []
    missing = [name for name in REPORTS_257 if not (root / "docs" / name).is_file()]
    if missing:
        findings.append("missing 2.5.7 reports: " + ", ".join(missing))
    return findings


def check_257_deep(root):
    findings = []
    try:
        findings_data = read_json(root / "docs" / "SECURITY_FINDINGS.json")
        if findings_data.get("release") != "2.5.7 RC":
            findings.append("SECURITY_FINDINGS.json release is not 2.5.7 RC")
        if not isinstance(findings_data.get("findings"), list) or not findings_data["findings"]:
            findings.append("2.5.7 security findings/regression register empty")
    except Exception as error:
        findings.append(f"2.5.7 security findings register invalid: {error}")
    try:
        matrix = (root / "docs" / "SECURITY_COVERAGE_MATRIX.md").read_text(encoding="utf-8")
        if "2.5.7" not in matrix or len(matrix.splitlines()) < 80:
            findings.append("2.5.7 security coverage matrix incomplete")
        report = (root / "docs" / "SECURITY_REGRESSION_REPORT.md").read_text(encoding="utf-8")
        if "PASS" not in report and "NOT_VERIFIED" not in report:
            findings.append("security regression report has no verified status")
    except OSError as error:
        findings.append(f"security report unreadable: {error}")
    try:
        from qa import security_phase2_cases
        categories = security_phase2_cases.all_cases()
        total = sum(len(value) for value in categories.values())
        if total < 1339 or len(categories) < 13:
            findings.append("Phase II scenario inventory regressed below 1339/13")
    except Exception as error:
        findings.append(f"Phase II scenario inventory failed: {error}")
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--level", choices=("fast", "release", "deep"), default="fast")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--bandit-report", type=Path)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    checks = {}
    findings = []

    workflow = gate1.check_workflows(root)
    checks["workflows_pinned_read_only"] = "PASS" if not workflow else "FAIL"
    findings += workflow
    ast_findings = gate1.check_runtime_ast(root)
    checks["runtime_no_dangerous_primitives"] = "PASS" if not ast_findings else "FAIL"
    findings += ast_findings
    secrets = gate2.check_secret_policy(root)
    checks["secrets_scan"] = "PASS" if not secrets else "FAIL"
    findings += secrets
    deps, dep_count = gate1.check_dependency_pins(root)
    checks["dependency_pins"] = "PASS" if not deps else "FAIL"
    findings += deps
    profile = gate1.check_profile(root)
    checks["systemd_hardening_profile"] = "PASS" if not profile else "FAIL"
    findings += profile
    static = check_257_static(root)
    checks["phase257_static_policy"] = "PASS" if not static else "FAIL"
    findings += static
    phase2_static = gate2.check_phase2_static(root)
    checks["phase2_static_policy"] = "PASS" if not phase2_static else "FAIL"
    findings += phase2_static

    if args.level in ("release", "deep"):
        legacy_sbom = gate2.check_sbom(root)
        checks["sbom_2562_cyclonedx"] = "PASS" if not legacy_sbom else "FAIL"
        findings += legacy_sbom
        sbom = check_sbom_257(root)
        checks["sbom_257_cyclonedx"] = "PASS" if not sbom else "FAIL"
        findings += sbom
        triage = gate2.check_triage(root, args.bandit_report)
        checks["bandit_triage_completeness"] = "PASS" if not triage else "FAIL"
        findings += triage
        manifest = gate2.check_release_manifest(root)
        checks["manifest_and_archive"] = "PASS" if not manifest else "FAIL"
        findings += manifest
        reports257 = check_257_reports(root)
        checks["release_257_reports_present"] = "PASS" if not reports257 else "FAIL"
        findings += reports257
        phase2_reports = [name for name in gate2.PHASE2_REPORTS
                          if not (root / "docs" / name).is_file()]
        checks["release_phase2_reports_present"] = "PASS" if not phase2_reports else "FAIL"
        findings += [f"missing Phase II report: {name}" for name in phase2_reports]

    if args.level == "deep":
        deep = gate2.check_deep(root)
        deep257 = check_257_deep(root)
        combined = deep + deep257
        checks["deep_coverage_and_inventory"] = "PASS" if not combined else "FAIL"
        findings += combined

    report = {
        "format": 2,
        "version": "2.5.7 RC",
        "level": args.level,
        "result": "PASS" if not findings else "FAIL",
        "checks": checks,
        "dependency_entries": dep_count,
        "findings": findings,
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
