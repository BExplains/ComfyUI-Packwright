from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from uuid import uuid4

import local_knowledge as notes
from sync_skill import FILES, local_documents


class LocalKnowledgeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.folder = self.root / "user" / "default" / "packwright"

    def test_only_selected_project_and_personal_notes(self):
        a, b = str(uuid4()), str(uuid4())
        self.assertEqual(notes.preferences(self.folder, a), {})
        self.assertFalse(self.folder.exists())
        notes.save(self.folder, "personal", None, "dark", "")
        self.assertEqual(notes.location(self.folder, "personal", None),
                         self.root / "user" / "packwright" / "user-knowledge.md")
        notes.save(self.folder, "project", a, "gold", "")
        notes.save(self.folder, "project", b, "blue", "")
        self.assertEqual(notes.preferences(self.folder, a), {"personal": "dark", "project": "gold"})
        self.assertEqual(notes.preferences(self.folder, b), {"personal": "dark", "project": "blue"})
        self.assertEqual(notes.preferences(self.folder, "general"), {"personal": "dark"})
        notes.save(self.folder, "project", a, "", "gold")
        self.assertFalse(notes.location(self.folder, "project", a).exists())
        self.assertEqual(notes.preferences(self.folder, a), {"personal": "dark"})
        self.assertEqual(notes.preferences(self.folder, b)["project"], "blue")

    def test_stale_editor_and_invalid_targets(self):
        notes.save(self.folder, "project", "general", "first", "")
        with self.assertRaises(ValueError):
            notes.save(self.folder, "project", "general", "second", "")
        self.assertEqual(notes.preferences(self.folder, "general"), {"project": "first"})
        for value in ("../escape", "", None, "/tmp", "a/b", "a" * 32):
            with self.assertRaises(ValueError):
                notes.save(self.folder, "project", value, "text", "")
        with self.assertRaises(ValueError):
            notes.save(self.folder, "personal", None, "x" * (notes.LIMIT + 1), "")

    def test_private_notes_excluded_from_skill_snapshot(self):
        for name in FILES:
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text("shared", encoding="utf8")
        notes.save(self.folder, "personal", None, "private", "")
        notes.save(self.folder, "project", "general", "private", "")
        self.assertEqual(set(local_documents(self.root).values()), {"shared"})

    def test_profiles_and_snapshot(self):
        manager = Mock()
        manager.get_request_user_filepath.side_effect = lambda req, *a, **kw: self.root / "user" / req
        a = notes.profile_root(manager, "first")
        b = notes.profile_root(manager, "second")
        data = notes.load_projects(a)
        project = str(uuid4())
        data["projects"].append({"id": project, "name": "Concert"})
        data["chats"].append({"id": "1", "project": project, "messages": [{"role": "user", "text": "hi"}]})
        notes.save(a, "project", project, "gold", "")
        rev = notes.save_projects(a, data)
        with self.assertRaises(FileExistsError):
            notes.save_projects(a, data)
        self.assertEqual(notes.load_projects(a), dict(data, revision=rev))
        self.assertEqual(notes.load_projects(b)["chats"], [])
        self.assertEqual(notes.preferences(b, project), {})
        self.assertEqual(notes.preferences(a, project), {"project": "gold"})
        notes.save(a, "personal", None, "shared", "")
        self.assertEqual(notes.preferences(b, project), {"personal": "shared"})
