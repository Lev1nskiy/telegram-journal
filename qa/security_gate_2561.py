"""Free, deterministic static Security Gate for Telegram Journal 2.5.6.1+.

Runs without network, secrets or third-party packages. Checks that release
workflows stay pinned and read-only, dangerous execution/deserialization
primitives are absent from runtime code, obvious credentials are not committed,
the optional systemd hardening profile is present, and dependency lock files
are fully pinned.  Complement it with pip-audit, bandit, regression and Linux
lifecycle gates in CI.
"""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "dist", "__pycache__", ".venv", "venv"}


def iter_files(root, suffixes):
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in suffixes:
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        yield path


def check_workflows(root):
    findings = []
    workflows = sorted((root / ".github" / "workflows").glob("*.yml"))
    if not workflows:
        findings.append("no workflows found")
    for path in workflows:
        text = path.read_text(encoding="utf-8")
        if "pull_request_target" in text:
            findings.append(f"{path.name}: pull_request_target is forbidden")
        if not re.search(r"^permissions:\s*\n\s+contents:\s*read\s*$", text, re.M):
            findings.append(f"{path.name}: top-level permissions contents: read required")
        lines = text.splitlines()
        for index, line in enumerate(lines):
            if "uses:" in line and not line.strip().startswith("#"):
                use = line.split("uses:", 1)[1].split("#", 1)[0].strip()
                if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}", use):
                    findings.append(f"{path.name}:{index + 1}: unpinned action {use}")
            if "uses: actions/checkout@" in line:
                indent = len(line) - len(line.lstrip())
                block = []
                for follow in lines[index + 1:]:
                    if follow.strip().startswith("- ") and len(follow) - len(follow.lstrip()) <= indent:
                        break
                    block.append(follow)
                if "persist-credentials: false" not in "\n".join(block):
                    findings.append(f"{path.name}:{index + 1}: checkout persists credentials")
    return findings


def check_runtime_ast(root):
    findings = []
    forbidden_imports = {"pickle", "marshal", "shelve", "dill", "yaml"}
    forbidden_calls = {"eval", "exec", "compile"}
    for path in list(iter_files(root, {".py"})):
        relative = path.relative_to(root)
        if relative.parts[0] in ("qa", "docs", "tests"):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as error:
            findings.append(f"{path.relative_to(root)}: syntax error {error.lineno}")
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in forbidden_imports and path.name not in ("tools/train_semantic_language_2511.py",):
                        findings.append(f"{path.relative_to(root)}:{node.lineno}: forbidden import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in forbidden_imports:
                    findings.append(f"{path.relative_to(root)}:{node.lineno}: forbidden import {node.module}")
            elif isinstance(node, ast.Call):
                name = ""
                if isinstance(node.func, ast.Name):
                    name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    name = node.func.attr
                if name in forbidden_calls and not (name == "compile" and path.name == "tools/release_manifest.py"):
                    # re.compile is a method call named compile; ignore when attribute is re.compile.
                    if not (name == "compile" and isinstance(node.func, ast.Attribute)
                            and isinstance(node.func.value, ast.Name) and node.func.value.id == "re"):
                        findings.append(f"{path.relative_to(root)}:{node.lineno}: forbidden call {name}")
                if name in ("Popen", "run", "call", "check_output", "check_call") and any(
                    kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True
                    for kw in node.keywords
                ):
                    findings.append(f"{path.relative_to(root)}:{node.lineno}: subprocess shell=True")
                if name == "load" and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "yaml":
                    findings.append(f"{path.relative_to(root)}:{node.lineno}: yaml.load forbidden")
    return findings


SECRET_PATTERNS = [
    ("telegram_bot_token", re.compile(r"(?<![0-9A-Za-z_-])[0-9]{8,10}:[A-Za-z0-9_-]{30,}(?![0-9A-Za-z_-])")),
    ("groq_api_key", re.compile(r"gsk_[A-Za-z0-9]{20,}")),
    ("age_secret_key", re.compile(r"AGE-SECRET-KEY-1[0-9A-Z]{20,}")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("openai_key", re.compile(r"sk-[A-Za-z0-9]{20,}")),
]


def check_secrets(root):
    findings = []
    suffixes = {".py", ".md", ".json", ".yml", ".yaml", ".sh", ".txt", ".example", ".lock", ".conf"}
    for path in iter_files(root, suffixes):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for name, pattern in SECRET_PATTERNS:
            match = pattern.search(text)
            if match:
                line = text.count("\n", 0, match.start()) + 1
                # Never print the secret value or a long prefix.
                findings.append(f"{path.relative_to(root)}:{line}: possible {name}")
                break
    return findings


def check_dependency_pins(root):
    findings = []
    count = 0
    for name in ("requirements.lock", "requirements-nlp.lock", "requirements-search.lock", "requirements-story.lock"):
        path = root / name
        if not path.is_file():
            findings.append(f"missing {name}")
            continue
        for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            if line.startswith("-"):
                # Only local pinned lock inclusion is allowed; index URLs,
                # find-links, editable/VCS options and remote includes are not.
                if not re.fullmatch(r"-r requirements(?:-nlp|-search|-story)?\.lock", line):
                    findings.append(f"{name}:{lineno}: unsupported dependency option")
                continue
            if not re.match(r"^[A-Za-z0-9_.-]+==[^\s;]+(?:\s+--hash=sha256:[0-9a-f]{64})*$", line):
                findings.append(f"{name}:{lineno}: unpinned or malformed requirement")
            count += 1
    return findings, count


def check_profile(root):
    findings = []
    path = root / "ops" / "telegram-journal-hardened.conf"
    if not path.is_file():
        return ["missing ops/telegram-journal-hardened.conf"]
    text = path.read_text(encoding="utf-8")
    required = (
        "NoNewPrivileges=true", "PrivateTmp=true", "ProtectSystem=strict",
        "ProtectHome=true", "ProtectKernelTunables=true", "ProtectKernelModules=true",
        "ProtectControlGroups=true", "RestrictSUIDSGID=true", "LockPersonality=true",
        "RestrictRealtime=true", "CapabilityBoundingSet=", "AmbientCapabilities=",
        "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6", "UMask=0077",
    )
    for directive in required:
        if directive not in text:
            findings.append(f"hardening profile missing {directive}")
    if "NOPASSWD" in text or "PasswordAuthentication yes" in text:
        findings.append("hardening profile contains unsafe authentication directive")
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    workflow = check_workflows(root)
    ast_findings = check_runtime_ast(root)
    secrets = check_secrets(root)
    deps, dep_count = check_dependency_pins(root)
    profile = check_profile(root)
    report = {
        "format": 1,
        "result": "PASS" if not (workflow or ast_findings or secrets or deps or profile) else "FAIL",
        "checks": {
            "workflows_pinned_read_only": "PASS" if not workflow else "FAIL",
            "runtime_no_dangerous_primitives": "PASS" if not ast_findings else "FAIL",
            "secrets_scan": "PASS" if not secrets else "FAIL",
            "dependency_pins": "PASS" if not deps else "FAIL",
            "systemd_hardening_profile": "PASS" if not profile else "FAIL",
        },
        "dependency_entries": dep_count,
        "findings": [*workflow, *ast_findings, *secrets, *deps, *profile],
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
