import copy
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("release", Path(__file__).with_name("publish-v125.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class PublicationChecks(unittest.TestCase):
    def setUp(self):
        self.expected, _ = m.inventory()
        self.draft = dict(id=52, tag_name=m.TAG, draft=True, prerelease=False,
                          target_commitish=m.TARGET, name="XJAUS v1.2.5",
                          body=(m.ROOT / "docs/release-notes-1.2.5.md").read_text())
        self.draft["assets"] = [
            dict(id=100+i, name=name, size=size, digest="sha256:"+digest, state="uploaded")
            for i, (name, (size, digest)) in enumerate(self.expected.items())
        ]

    def test_exact_snapshot(self):
        self.assertEqual(len(m.snapshot(self.draft, self.expected, 52, draft=True)), 8)

    def test_reject_wrong_id_tag_target_notes_and_visibility(self):
        for field in ("tag_name", "target_commitish", "body", "draft", "name", "id", "prerelease"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                m.snapshot({**self.draft, field: None if field != "prerelease" else True},
                           self.expected, 52, draft=True)

    def test_reject_modified_missing_duplicate_and_extra_assets(self):
        for change in ("size", "digest", "name", "state", "remove", "duplicate", "extra"):
            d = copy.deepcopy(self.draft)
            if change == "remove":
                d["assets"].pop()
            elif change == "duplicate":
                d["assets"].append(copy.deepcopy(d["assets"][0]))
            elif change == "extra":
                d["assets"].append(dict(name="unexpected"))
            else:
                d["assets"][0][change] = 0
            with self.subTest(change=change), self.assertRaises(ValueError):
                m.snapshot(d, self.expected, 52, draft=True)

    @patch.object(m, "api")
    def test_no_write_outside_protected_workflow(self, api):
        with patch.object(sys, "argv", ["publish-v125.py", "publish", "52"]), patch.dict(m.os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                m.main()
        api.assert_not_called()

    def test_verify_draft_does_not_patch(self):
        with patch.object(sys, "argv", ["publish-v125.py", "verify-draft", "52"]), \
             patch.object(m, "api", return_value=self.draft) as api, \
             patch.object(m, "check_not_tagged"), patch.object(m, "fetch_bytes") as fetch:
            m.main()
        api.assert_called_once_with("releases/52")
        fetch.assert_called_once()

    def test_modified_snapshot_blocks_patch(self):
        modified = copy.deepcopy(self.draft)
        modified["assets"][0]["id"] = 99
        with patch.object(sys, "argv", ["publish-v125.py", "publish", "52"]), \
             patch.object(m, "api", side_effect=[self.draft, modified]) as api, \
             patch.object(m, "require_workflow"), patch.object(m, "check_not_tagged"), patch.object(m, "fetch_bytes"):
            with self.assertRaises(ValueError):
                m.main()
        self.assertTrue(all(len(c.args) == 1 for c in api.call_args_list))


if __name__ == "__main__":
    unittest.main()
