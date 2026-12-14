"""Small local round trips exercising the same snapshot path as the Hub driver."""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from participant.initial_experiment import continuity as c


class LocalStore:
    def __init__(self):
        self.revisions = [{}]
        self.downloads = []

    def head(self, revision=None):
        return str(len(self.revisions) - 1) if revision is None else revision

    def paths(self, paths, rev):
        data = self.revisions[int(rev)]
        return {
            p: SimpleNamespace(
                blob_id=c.sha(data[p]),
                size=len(data[p]),
                lfs=SimpleNamespace(sha256=c.sha(data[p])),
            )
            for p in paths
            if p in data
        }

    def commit(self, items, msg, parent=None):
        if parent is not None:
            assert parent == self.head()
        data = self.revisions[-1].copy()
        for path, value in items:
            data[path] = value if isinstance(value, bytes) else value.read_bytes()
        self.revisions.append(data)
        return self.head()

    def download(self, path, rev, cache):
        self.downloads.append(path)
        out = Path(cache) / ("local-" + c.sha(path.encode()))
        out.write_bytes(self.revisions[int(rev)][path])
        return out


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.staged = self.root / "staged"
        self.staged.mkdir()
        self.store = LocalStore()

    def backup(self, tag, metadata=None):
        path = self.root / "metadata.json"
        if metadata is not None:
            path.write_text(json.dumps(metadata))
        args = SimpleNamespace(
            source=self.staged,
            metadata=path if metadata is not None else None,
            snapshot=tag,
            receipt=None,
        )
        with tempfile.TemporaryDirectory(dir=self.root) as temp:
            return c.backup(self.store, args, Path(temp))

    def restore(self, tag="latest", revision=None):
        args = SimpleNamespace(
            snapshot=tag,
            revision=revision,
            command="restore",
            dest=self.root / "restored",
        )
        with tempfile.TemporaryDirectory(dir=self.root) as temp:
            return c.retrieve(self.store, args, Path(temp))

    def test_incremental_pinned_restore_and_conflicting_snapshot(self):
        path = self.staged / "files/phyrc-initial"
        path.mkdir(parents=True)
        (path / "queue.py").write_bytes(b"run")
        (path / "queue.py").chmod(0o750)
        (path / "empty").touch()
        (path / "pending").mkdir(mode=0o750)
        block = b"checkpoint" * (c.WITHIN_PACK // 10 + 1)
        (path / "params").write_bytes(block)
        _, rev1, first = self.backup("first")
        count = first["uploaded_objects"]
        self.assertEqual((count, first["readback_objects"]), (2, 2))
        _, again, repeated = self.backup("first")
        self.assertEqual(
            (again, repeated["uploaded_objects"], repeated["readback_objects"]),
            (rev1, 0, 0),
        )
        (path / "queue.py").write_bytes(b"updated")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.backup("first")
        self.backup("second")
        self.restore(revision=rev1)
        restored = self.root / "restored/files/phyrc-initial"
        self.assertEqual((restored / "queue.py").read_bytes(), b"run")
        self.assertEqual((restored / "queue.py").stat().st_mode & 0o777, 0o750)
        self.assertEqual((restored / "params").read_bytes(), block)
        self.assertTrue((restored / "empty").is_file())
        self.assertEqual((restored / "pending").stat().st_mode & 0o777, 0o750)
        self.restore(revision=rev1)
        with self.assertRaisesRegex(ValueError, "other data"):
            self.restore()
        self.assertEqual((restored / "queue.py").read_bytes(), b"run")

    def test_delayed_payload_and_legacy_latest_use_utc_freeze_order(self):
        (self.staged / "queue").write_text("new")
        self.backup("newer", {"staged_utc": "2026-12-10T15:00:00+09:00"})
        # Model a pointer emitted by the original client, where "started" referred
        # to transfer time, not freeze time.
        ptr = json.loads(self.store.revisions[-1][c.LATEST])
        del ptr["staged_utc"]
        self.store.commit([(c.LATEST, c.encode(ptr))], "legacy")
        (self.staged / "queue").write_text("old")
        self.backup("older", {"staged_utc": "2026-12-10T05:59:00+00:00"})
        self.assertEqual(
            json.loads(self.store.revisions[-1][c.LATEST])["snapshot"], "newer"
        )
        (self.staged / "queue").write_text("latest")
        self.backup("newest", {"staged_utc": "2026-12-10T01:01:00-05:00"})
        latest = json.loads(self.store.revisions[-1][c.LATEST])
        self.assertEqual(
            (latest["snapshot"], latest["staged_utc"]),
            ("newest", "2026-12-10T06:01:00.000000+00:00"),
        )
        original = self.store.head()
        self.backup("newest", {"staged_utc": "2026-12-10T01:01:00-05:00"})
        self.assertEqual(self.store.head(), original)

    def test_pack_can_have_multiple_member_boundaries(self):
        for base, contents in (
            ("a/b", {"p": b"abc"}),
            ("c/d", {"p": b"a", "q": b"bc"}),
        ):
            folder = self.staged / base
            folder.mkdir(parents=True)
            for name, value in contents.items():
                (folder / name).write_bytes(value)
        manifest, _, _ = self.backup("grouped")
        self.assertEqual(len(manifest["objects"]), 1)
        self.restore()
        self.assertEqual((self.root / "restored/c/d/q").read_bytes(), b"bc")

    def test_corruption_and_traversal_fail_before_exposing_destination(self):
        (self.staged / "job").write_text("v1")
        manifest, rev, _ = self.backup("checked")
        digest = next(iter(manifest["objects"]))
        corrupt = self.store.revisions[int(rev)]
        corrupt[c.object_path(digest)] = b"v2"
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            self.restore("checked")
        self.assertFalse((self.root / "restored").exists())
        manifest["files"][0]["path"] = "../escape"
        corrupt[c.manifest_path("checked")] = c.encode(manifest)
        with self.assertRaisesRegex(ValueError, "Disallowed"):
            self.restore("checked")
        self.assertFalse((self.root / "escape").exists())

    def test_external_hardlink_created_while_reading_preserves_contents(self):
        p = self.staged / "image"
        p.write_bytes(b"immutable image")
        other = self.root / "concurrent-rehearsal"

        class Rehearsal:
            def write(self, block):
                os.link(p, other)

        got = c.copy_file(p, p.stat(), Rehearsal(), hashlib.sha256())
        self.assertEqual(got, c.sha(b"immutable image"))
        p.unlink()
        self.assertEqual(other.read_bytes(), b"immutable image")

    def test_source_symlinks_and_auth_material_are_rejected(self):
        target = self.root / "elsewhere"
        target.write_text("example")
        (self.staged / "link").symlink_to(target)
        with self.assertRaisesRegex(ValueError, "regular files"):
            self.backup("unsafe")
        (self.staged / "link").unlink()
        (self.staged / ".netrc").write_text("example")
        with self.assertRaisesRegex(ValueError, "Disallowed"):
            self.backup("unsafe")


if __name__ == "__main__":
    unittest.main()


def test_restored_actor_cannot_start_new_gpt_work(monkeypatch):
    import pytest
    from participant.collection import codex_actor
    from participant.initial_experiment import clean_host
    clean_host.require_current_actor()
    monkeypatch.setattr(codex_actor, "SUPPORTED_CLI", "codex-cli 0.166.0")
    with pytest.raises(RuntimeError, match="restore verification only"):
        clean_host.require_current_actor()
    monkeypatch.setattr(codex_actor, "SUPPORTED_CLI", "codex-cli 0.177.4")
    monkeypatch.setattr(codex_actor, "SUPPORTED_MODEL_EFFORTS", {("gpt-6.3-astra", "medium")})
    with pytest.raises(RuntimeError, match="restore verification only"):
        clean_host.require_current_actor()
