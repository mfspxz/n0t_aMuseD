"""Backup engine tests: fake workspace over fake rclone processes.

No network, no rclone binary, no Drive: FakeClient serves listings from a
dict and FakePopen swallows what would have been piped into `rclone rcat`.
The src-subfolder test is a regression guard — that path used to upload
`backup/b.bin` to the destination root instead of `b.bin`.
"""
import io
import json
import types
import unittest

from muse_drive.backup import run_backup, walk_workspace


class FakeClient:
    def __init__(self, files: dict[str, bytes], dirs=()):
        self.files = dict(files)
        self.dirs = set(dirs)

    def list_dir(self, rel: str) -> list[dict]:
        prefix = rel + "/" if rel else ""
        names = set()
        for d in self.dirs:
            if d.startswith(prefix) and d != rel and "/" not in d[len(prefix):]:
                names.add(d[len(prefix):])
        for f in self.files:
            if f.startswith(prefix) and "/" not in f[len(prefix):]:
                names.add(f[len(prefix):])
        out = []
        for name in sorted(names):
            child = prefix + name
            if child in self.dirs:
                out.append({"name": name, "type": "directory"})
            else:
                out.append({"name": name, "type": "file", "size": len(self.files[child])})
        return out

    def read_file(self, rel: str, offset: int = 0, length=None) -> bytes:
        data = self.files[rel]
        end = len(data) if length is None else offset + length
        return data[offset:end]


class _Stdin:
    def __init__(self, sink):
        self.buf = bytearray()
        self.sink = sink

    def write(self, data):
        self.buf += data
        return len(data)

    def close(self):
        self.sink.append(bytes(self.buf))


class FakePopen:
    def __init__(self, cmd, rc=0, err=b"", **kwargs):
        self.cmd = list(cmd)
        self.rc = rc
        self.uploads: list[bytes] = []
        self.stdin = _Stdin(self.uploads)
        self.stderr = io.BytesIO(err)
        self.killed = False

    def wait(self):
        return self.rc

    def kill(self):
        self.killed = True


class FakeRun:
    def __init__(self, lsd_ok=True, dest_rows=None):
        self.lsd_ok = lsd_ok
        self.dest_rows = dest_rows or []
        self.calls = []

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        if cmd[1] == "lsd":
            return types.SimpleNamespace(returncode=0 if self.lsd_ok else 1,
                                         stdout="", stderr="" if self.lsd_ok else "no token")
        if cmd[1] == "lsjson":
            return types.SimpleNamespace(returncode=0, stdout=json.dumps(self.dest_rows), stderr="")
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient(
            {"a.txt": b"aaa", "sub/b.bin": b"bbbb", "keep.txt": b"old"},
            dirs={"sub", "empty"},
        )
        self.run = FakeRun(dest_rows=[{"Path": "keep.txt", "Size": 3, "IsDir": False},
                                      {"Path": "sub", "Size": -1, "IsDir": True}])
        self.procs = []

        def popen(cmd, **kwargs):
            proc = FakePopen(cmd)
            self.procs.append(proc)
            return proc

        self.popen = popen

    def _run(self, **kw):
        kw.setdefault("popen", self.popen)
        kw.setdefault("run", self.run)
        return run_backup(self.client, "rclone", "gdrive:backup", **kw)

    def test_walk_finds_files_and_dirs(self):
        files, dirs = walk_workspace(self.client)
        self.assertEqual(sorted(f for f, _ in files), ["a.txt", "keep.txt", "sub/b.bin"])
        self.assertIn("empty", dirs)

    def test_walk_reports_progress_per_folder(self):
        seen = []
        walk_workspace(self.client, progress=lambda d, f, b: seen.append((d, f, b)))
        # One report per folder the gateway answered: root, empty, sub.
        self.assertEqual(seen, [(1, 2, 6), (2, 2, 6), (3, 3, 10)])

    def test_run_backup_journals_walk_progress(self):
        seen = []
        summary = self._run(walk_progress=lambda d, f, b: seen.append((d, f, b)))
        self.assertTrue(summary["ok"])
        self.assertEqual(seen[-1][1], summary["files"])

    def test_uploads_only_missing_or_changed_files(self):
        summary = self._run()
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["uploaded"], 2)
        self.assertEqual(summary["skipped"], 1)
        # Benchmark fields must survive every run: bytes actually sent, dir
        # count, and the per-phase timing breakdown used by the bench log.
        self.assertEqual(summary["uploaded_bytes"], 3 + 4)
        self.assertEqual(summary["dirs"], 2)
        for key in ("probe_s", "walk_s", "dest_list_s", "upload_s",
                    "finish_s", "total_s"):
            self.assertIn(key, summary["timings"])
        targets = sorted(p.cmd[2] for p in self.procs)
        self.assertEqual(targets, ["gdrive:backup/a.txt", "gdrive:backup/sub/b.bin"])
        by_target = {p.cmd[2]: p.uploads[0] for p in self.procs}
        self.assertEqual(by_target["gdrive:backup/a.txt"], b"aaa")
        self.assertEqual(by_target["gdrive:backup/sub/b.bin"], b"bbbb")
        self.assertTrue(all("rcat" == p.cmd[1] for p in self.procs))

    def test_dry_run_touches_nothing(self):
        summary = self._run(dry_run=True)
        self.assertTrue(summary["dry_run"])
        self.assertEqual(self.procs, [])
        self.assertEqual(summary["uploaded"], 0)
        self.assertEqual(summary["skipped"], 1)
        self.assertFalse(any(c[1] in ("mkdir", "delete") for c in self.run.calls))

    def test_empty_dirs_are_created(self):
        self._run()
        mkdirs = [c for c in self.run.calls if c[1] == "mkdir"]
        self.assertEqual(len(mkdirs), 1)
        self.assertEqual(mkdirs[0][2], "gdrive:backup/empty")

    def test_sync_deletes_destination_extras(self):
        self.run.dest_rows.append({"Path": "stale.txt", "Size": 1, "IsDir": False})
        summary = self._run(sync=True)
        self.assertEqual(summary["deleted"], 1)
        deletes = [c for c in self.run.calls if c[1] == "delete"]
        self.assertEqual(len(deletes), 1)
        self.assertIn("--files-from-raw", deletes[0])

    def test_upload_failure_is_reported_not_raised(self):
        def popen(cmd, **kwargs):
            proc = FakePopen(cmd, rc=1, err=b"boom")
            self.procs.append(proc)
            return proc

        summary = self._run(popen=popen)
        self.assertFalse(summary["ok"])
        self.assertEqual(summary["failed_count"], 2)
        self.assertIn("boom", summary["failed"][0]["error"])

    def test_unusable_destination_stops_early(self):
        self.run.lsd_ok = False
        summary = self._run()
        self.assertFalse(summary["ok"])
        self.assertEqual(summary["error"], "destination is not usable")
        self.assertEqual(self.procs, [])

    def test_src_subfolder_is_relative(self):
        summary = self._run(src="sub")
        self.assertEqual(summary["uploaded"], 1)
        self.assertEqual(self.procs[0].cmd[2], "gdrive:backup/b.bin")


if __name__ == "__main__":
    unittest.main()
