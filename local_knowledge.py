"""Profile data lives under ComfyUI’s configured user directory."""
import json
import os
from pathlib import Path
import tempfile
from uuid import UUID, uuid4

LIMIT = 16000


def profile_root(manager, request):
    folder = manager.get_request_user_filepath(request, None, create_dir=False)
    if not folder:
        raise ValueError("ComfyUI profile unavailable.")
    return Path(folder).resolve() / "packwright"


def location(root, scope, project):
    if scope == "personal":
        return root.parent.parent / "packwright" / "user-knowledge.md"
    if scope != "project" or not isinstance(project, str):
        raise ValueError("Invalid knowledge scope or project.")
    if project != "general" and str(UUID(project)) != project:
        raise ValueError("Invalid project ID.")
    return root / "projects" / project / "project-knowledge.md"


def checked(path):
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("Local knowledge requires a regular file outside linked folders.")
    return path


def read(root, scope, project):
    path = checked(location(root, scope, project))
    try:
        with path.open(encoding="utf-8-sig") as file:
            text = file.read(LIMIT + 1)
    except FileNotFoundError:
        return ""
    if len(text) > LIMIT:
        raise ValueError(f"Shorten {path.name} to {LIMIT} characters.")
    return text


def save(root, scope, project, text, original):
    if not isinstance(text, str) or len(text) > LIMIT:
        raise ValueError(f"Use up to {LIMIT} characters.")
    if read(root, scope, project) != original:
        raise ValueError("Notes changed elsewhere. Copy your edits and reopen the editor.")
    path = location(root, scope, project)
    if not text.strip():
        path.unlink(missing_ok=True)
        return
    atomic_write(path, text)


def atomic_write(path, text):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        pending = Path(tmp.name)
    try:
        pending.write_text(text, encoding="utf8")
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def preferences(root, project):
    notes = {"personal": read(root, "personal", None)}
    if project is not None:
        notes["project"] = read(root, "project", project)
    return {scope: text for scope, text in notes.items() if text.strip()}


def load_projects(root):
    path = checked(root / "projects.json")
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except FileNotFoundError:
        return {"revision": None, "projects": [{"id": "general", "name": "General"}], "chats": []}


def save_projects(root, data):
    projects, chats = data["projects"], data["chats"]
    if not isinstance(projects, list) or not isinstance(chats, list):
        raise ValueError("Invalid project data.")
    ids = set()
    for project in projects:
        location(root, "project", project["id"])
        ids.add(project["id"])
        if not isinstance(project["name"], str):
            raise ValueError("Invalid project name.")
    if "general" not in ids or len(ids) != len(projects):
        raise ValueError("Invalid project list.")
    for chat in chats:
        if chat["project"] not in ids or not isinstance(chat["messages"], list):
            raise ValueError("Invalid conversation.")
    if load_projects(root)["revision"] != data["revision"]:
        raise FileExistsError("Projects changed in another tab. Reload before editing.")
    revision = uuid4().hex
    snapshot = {"revision": revision, "projects": projects, "chats": chats}
    atomic_write(root / "projects.json", json.dumps(snapshot, ensure_ascii=False, indent=2))
    return revision
