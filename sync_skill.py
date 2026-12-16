"""Explicitly refresh the bundled Packwright instructions. No executable files are fetched."""
import argparse
from pathlib import Path
import json
import os
import tempfile
import urllib.request
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent
FILES = ("SKILL.md", "Roles/Packwright/packwright.md", "Roles/Packwright/packwright-knowledge.md")


def fetch(url):
    with urllib.request.urlopen(url, timeout=20) as response:
        data = response.read(250001)
        if len(data) > 250000:
            raise ValueError("Unexpected document size")
        return data.decode("utf-8-sig")


def guide(name):
    return (name.lower() not in {"user-knowledge.md", "project-knowledge.md"}
            and name.endswith("-knowledge.md") and len(name) > len("-knowledge.md")
            and "/" not in name and "\\" not in name and not name.startswith("."))


def local_documents(base):
    folder = base / "knowledge"
    guides = sorted(
        p.relative_to(base).as_posix() for p in folder.glob("*-knowledge.md")
        if guide(p.name) and p.is_file() and not p.is_symlink()
    )
    return {f: (base / f).read_text(encoding="utf-8-sig") for f in (*FILES, *guides)}


def remote_documents():
    api = "https://api.github.com/repos/BExplains/packwright"
    revision = json.loads(fetch(api + "/commits/main"))["sha"]
    tree = json.loads(fetch(f"{api}/git/trees/{revision}?recursive=1"))
    if tree.get("truncated"):
        raise ValueError("Incomplete repository listing. Keeping the installed snapshot.")
    guides = sorted(
        item["path"] for item in tree["tree"]
        if item["type"] == "blob" and item["mode"] in ("100644", "100755")
        and item["path"].startswith("knowledge/") and guide(item["path"].removeprefix("knowledge/"))
    )
    root = f"https://raw.githubusercontent.com/BExplains/packwright/{revision}/"
    return revision, {f: fetch(root + quote(f)) for f in (*FILES, *guides)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", type=Path, help="Path to an installed Packwright skill")
    args = parser.parse_args()
    if args.local:
        revision = "local"
        docs = local_documents(args.local)
    else:
        revision, docs = remote_documents()
    if "name: packwright" not in docs[FILES[0]] or not all(v.strip() for v in docs.values()):
        raise ValueError("Invalid Packwright skill")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=ROOT, delete=False) as tmp:
        json.dump(dict(revision=revision, documents=docs), tmp, ensure_ascii=False, indent=2)
        tmp.write("\n")
    os.replace(tmp.name, ROOT / "skill.json")
    print("Packwright skill updated", revision)


if __name__ == "__main__":
    main()
