"""Сборка и проверка релизного манифеста по неизменяемым Git-объектам."""
import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile

BASELINE = "996471ed245d709ec61c20b7510de46059fe1c7a"
MODELS = {
    "nlp/model-v1.sha256": "nlp/intent-v1.json.gz",
    "nlp/v2/model.sha256": "nlp/v2/eligibility-v2.json.gz",
    "nlp/v3/actionability-v3.sha256": "nlp/v3/actionability-v3.json.gz",
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def git(repo, *args, data=None):
    return subprocess.run(["git", "-C", str(repo), *args], input=data,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout


def tree_files(repo, ref):
    """Читаем raw blobs одним cat-file; рабочая директория не участвует."""
    tree = git(repo, "rev-parse", "--verify", ref + "^{tree}").decode().strip()
    objects = []
    for record in git(repo, "ls-tree", "-rz", "--full-tree", tree).split(b"\0"):
        if not record:
            continue
        header, name = record.split(b"\t", 1)
        mode, kind, oid = header.split()
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            raise ValueError("В релизе недопустим symlink/submodule: " + name.decode())
        objects.append((name.decode("utf-8"), oid))
    raw = git(repo, "cat-file", "--batch", data=b"".join(oid + b"\n" for _, oid in objects))
    files, offset = {}, 0
    for name, oid in objects:
        end = raw.index(b"\n", offset)
        returned, kind, size = raw[offset:end].split()
        if returned != oid or kind != b"blob":
            raise ValueError("Неожиданный ответ git cat-file")
        start = end + 1
        offset = start + int(size)
        files[name] = raw[start:offset]
        if raw[offset:offset + 1] != b"\n":
            raise ValueError("Неполный Git blob")
        offset += 1
    if offset != len(raw):
        raise ValueError("Лишние данные git cat-file")
    return tree, files


def deployable(name):
    # Эти два пути нужны только Git/Actions и не входят в область установщика.
    return name != "SHA256SUMS" and name != ".gitattributes" and not name.startswith(".github/")


def safe_name(name):
    path = PurePosixPath(name)
    if (path.is_absolute() or path.as_posix() != name or ".." in path.parts
            or any(c in name for c in "\r\n\0\\")
            or any(p.startswith(".") and p != ".gitignore" for p in path.parts)):
        raise ValueError("Небезопасный путь манифеста: " + name)


def render(files):
    lines = []
    for name in sorted(files):
        if deployable(name):
            safe_name(name)
            lines.append(sha256(files[name]) + "  " + name + "\n")
    return "".join(lines).encode("utf-8")


def parse(data):
    entries = {}
    for line in data.decode("utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match or match[2] in entries:
            raise ValueError("Некорректная или повторная запись SHA256SUMS")
        safe_name(match[2])
        entries[match[2]] = match[1]
    return entries


def verify_models(files):
    result = {}
    for sidecar, model in MODELS.items():
        expected = files[sidecar].decode("ascii").strip()
        if not re.fullmatch(r"[0-9a-f]{64}", expected) or sha256(files[model]) != expected:
            raise ValueError("Нарушена внутренняя контрольная сумма модели: " + model)
        result[model] = expected
    sidecar='nlp/v4/conversation-v4.sha256';model='nlp/v4/conversation-v4.json.gz'
    if sidecar in files:
        expected=files[sidecar].decode('ascii').strip()
        if not re.fullmatch(r'[0-9a-f]{64}',expected) or sha256(files[model])!=expected:
            raise ValueError('Нарушена контрольная сумма разговорной модели V4')
        result[model]=expected
    if 'search_models.json' in files:
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        from search_model import validate_registry
        validate_registry(json.loads(files['search_models.json']))
    return result


def verify_baseline(repo, files, ref=BASELINE, sidecar="ops/baseline_2_4_6.sha256"):
    tree, baseline = tree_files(repo, ref)
    entries = parse(baseline["SHA256SUMS"])
    expected_names = {name for name in baseline if deployable(name)}
    if set(entries) != expected_names:
        raise ValueError("Неполный манифест подлинного baseline: " + ref)
    for name, expected in entries.items():
        if sha256(baseline[name]) != expected:
            raise ValueError("Повреждён подлинный baseline: " + name)
    verify_models(baseline)
    expected = baseline["SHA256SUMS"] + (sha256(baseline["SHA256SUMS"]) + "  SHA256SUMS\n").encode()
    if files[sidecar] != expected:
        raise ValueError("Эталон установщика не совпадает с подлинным Git baseline: " + ref)
    result = {"commit": ref, "tree": tree, "entries": len(entries),
              "manifest_sha256": sha256(baseline["SHA256SUMS"]), "result": "PASS"}
    if ref == BASELINE and "ops/baseline_2_4_8.sha256" in files:
        current=verify_baseline(repo,files,'495ae861b228b8e67467dfb6037b2fac3e10bc11','ops/baseline_2_4_8.sha256')
        previous=verify_baseline(repo,files,'c4a34628a839649c887a87fa1be4ea1797fe0125','ops/baseline_2_4_7.sha256')
        previous['previous_baseline']=result
        current['previous_baseline']=previous
        if 'ops/baseline_2_5_0.sha256' in files:
            hotfix=verify_baseline(repo,files,'cf62d2a9de3f991c96009547a4741a3045543be4','ops/baseline_2_5_0.sha256')
            hotfix['previous_baseline']=current
            if 'ops/baseline_2_5_0_1.sha256' in files:
                latest=verify_baseline(repo,files,'1b35dc05cdfbd6b1346df7b5881b65f4c639eb08','ops/baseline_2_5_0_1.sha256')
                latest['previous_baseline']=hotfix
                if 'ops/baseline_2_5_0_2.sha256' in files:
                    current=verify_baseline(repo,files,'3467fd9931b46c3408dffa38c271f3bd5fab854c','ops/baseline_2_5_0_2.sha256')
                    current['previous_baseline']=latest
                    if 'ops/baseline_2_5_0_3.sha256' in files:
                        candidate=verify_baseline(repo,files,'b0d5127d3c65f4829d13eb1e2936aa97c111e33b','ops/baseline_2_5_0_3.sha256')
                        candidate['previous_baseline']=current
                        if 'ops/baseline_2_5_1.sha256' in files:
                            latest=verify_baseline(repo,files,'8e2b0a05ad1534a458f28e1da5236ced8a5c69fd','ops/baseline_2_5_1.sha256')
                            latest['previous_baseline']=candidate
                            if 'ops/baseline_2_5_1_1.sha256' in files:
                                deployed=verify_baseline(repo,files,'d657f9832db406037db7f5b0130f4a9e967584d2','ops/baseline_2_5_1_1.sha256')
                                deployed['previous_baseline']=latest
                                if 'ops/baseline_2_5_2.sha256' in files:
                                    stable=verify_baseline(repo,files,'caf1f9ab6859fe0d9cbf0b2523a84d47a669118f','ops/baseline_2_5_2.sha256')
                                    stable['previous_baseline']=deployed
                                    return stable
                                return deployed
                            return latest
                        return candidate
                    return current
                return latest
            return hotfix
        return current
    if ref == BASELINE and "ops/baseline_2_4_7.sha256" in files:
        current = verify_baseline(repo, files, "c4a34628a839649c887a87fa1be4ea1797fe0125", "ops/baseline_2_4_7.sha256")
        current["previous_baseline"] = result
        return current
    return result


def verify(repo, ref, root=None, archive=False):
    tree, files = tree_files(repo, ref)
    expected = render(files)
    if files.get("SHA256SUMS") != expected:
        actual = parse(files.get("SHA256SUMS", b""))
        wanted = parse(expected)
        differences = sorted(n for n in actual.keys() | wanted.keys() if actual.get(n) != wanted.get(n))
        raise ValueError("SHA256SUMS не соответствует Git-дереву: " + ", ".join(differences))
    entries = parse(expected)
    report = {"format": 1, "tree": tree, "entries": len(entries), "git_blobs": "PASS",
              "manifest_sha256": sha256(expected), "models": verify_models(files),
              "baseline": verify_baseline(repo, files)}
    if root is not None:
        for name in [*entries, "SHA256SUMS"]:
            path = root / name
            if path.is_symlink() or path.resolve() != root.resolve() / name or path.read_bytes() != files[name]:
                raise ValueError("Байты checkout отличаются от Git: " + name)
        report["checkout"] = "PASS"
    if archive:
        raw = git(repo, "archive", "--format=tar", ref)
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as bundle:
            members = {m.name: m for m in bundle.getmembers() if not m.isdir()}
            if set(members) != set(files):
                raise ValueError("git archive содержит другой набор файлов")
            for name, data in files.items():
                member = members[name]
                if not member.isfile() or bundle.extractfile(member).read() != data:
                    raise ValueError("git archive отличается от Git blob: " + name)
        report["git_archive"] = "PASS"
    report["result"] = "PASS"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("generate", "verify"))
    parser.add_argument("--tree", default="HEAD", help="Коммит либо tree, включая git write-tree")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--root", type=Path, help="Проверить реальные байты checkout")
    parser.add_argument("--archive", action="store_true", help="Также проверить git archive")
    args = parser.parse_args()
    if args.action == "generate":
        _, files = tree_files(args.repo, args.tree)
        if args.output is None:
            parser.error("Для generate обязателен --output")
        args.output.write_bytes(render(files))
        print("SHA256SUMS создан из Git blobs; добавьте его в индекс и проверьте финальное дерево.")
    else:
        report = verify(args.repo, args.tree, args.root, args.archive)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_bytes((json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode())
        print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
