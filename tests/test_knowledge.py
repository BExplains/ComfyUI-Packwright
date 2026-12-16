import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import sync_skill as skill


class KnowledgeTests(unittest.TestCase):
    def test_local_and_remote_discover_same_guides(self):
        guides = ["knowledge/h3-knowledge.md", "knowledge/new-knowledge.md"]
        paths = [*skill.FILES, *reversed(guides), "knowledge/notes.md",
                 "knowledge/user-knowledge.md", "knowledge/project-knowledge.md",
                 "knowledge/sub/other-knowledge.md", "outside-knowledge.md"]
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            for name in paths:
                path = base / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name, encoding="utf8")
            docs = skill.local_documents(base)
        self.assertEqual(list(docs), [*skill.FILES, *guides])

        def fetch(url):
            if url.endswith("/commits/main"):
                return json.dumps({"sha": "rev"})
            if url.endswith("/git/trees/rev?recursive=1"):
                tree = [dict(type="blob", mode="100644", path=p) for p in paths]
                tree.append(dict(type="blob", mode="120000", path="knowledge/link-knowledge.md"))
                return json.dumps({"tree": tree})
            self.assertIn("/rev/", url)
            return url.split("/rev/")[1]

        with patch.object(skill, "fetch", side_effect=fetch):
            self.assertEqual(skill.remote_documents(), ("rev", docs))

    def test_incomplete_listing_stops_sync(self):
        with patch.object(skill, "fetch", side_effect=['{"sha":"rev"}', '{"truncated":true}']):
            with self.assertRaises(ValueError):
                skill.remote_documents()
