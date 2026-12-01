import unittest
from pathlib import Path
from unittest.mock import MagicMock

from muse_drive.client import MuseWorkspaceClient
from muse_drive.gateway import GatewayError


class TestClientFileOperations(unittest.TestCase):
    def setUp(self):
        self.client = MuseWorkspaceClient(cookies_path=Path("/tmp/fake_cookies.txt"))
        self.gateway = MagicMock()
        self.client._get_client = MagicMock(return_value=self.gateway)
        self.client._reset_client = MagicMock()

    def test_delete_sends_workspace_path_and_invalidates(self):
        self.gateway.call_json.return_value = {"ok": True}
        self.client.delete("notes/today.txt")
        self.gateway.call_json.assert_called_once_with(
            "fs.delete", body={"path": "workspace/notes/today.txt", "recursive": False}
        )

    def test_delete_recursive_flag(self):
        self.gateway.call_json.return_value = {"ok": True}
        self.client.delete("notes", recursive=True)
        self.gateway.call_json.assert_called_once_with(
            "fs.delete", body={"path": "workspace/notes", "recursive": True}
        )

    def test_delete_missing_is_ignored_when_requested(self):
        self.gateway.call_json.side_effect = GatewayError(404, "not found")
        self.client.delete("gone.txt", missing_ok=True)

    def test_delete_errors_surface_by_default(self):
        self.gateway.call_json.side_effect = GatewayError(404, "not found")
        with self.assertRaises(GatewayError):
            self.client.delete("gone.txt")

    def test_mkdir_sends_workspace_path(self):
        self.gateway.call_json.return_value = {"ok": True}
        self.client.mkdir("new-dir")
        self.gateway.call_json.assert_called_once_with(
            "fs.mkdir", body={"path": "workspace/new-dir", "recursive": True}
        )

    def test_rename_uses_live_shape(self):
        self.gateway.call_json.return_value = {"ok": True}
        self.client.rename("a.txt", "b.txt")
        self.gateway.call_json.assert_called_once_with(
            "fs.rename",
            body={"source": "workspace/a.txt", "destination": "workspace/b.txt", "create_parent": True},
        )

    def test_rename_errors_propagate(self):
        self.gateway.call_json.side_effect = GatewayError(400, "nope")
        with self.assertRaises(GatewayError):
            self.client.rename("a.txt", "b.txt")

    def test_stat_404_is_cached_as_missing(self):
        self.gateway.call_json.side_effect = GatewayError(404, {"error": {"code": "not_found"}})
        self.assertIsNone(self.client.stat("gone.txt"))
        self.assertIsNone(self.client.stat("gone.txt"))
        self.assertEqual(self.gateway.call_json.call_count, 1)

    def test_stat_transient_error_propagates_without_negative_cache(self):
        self.gateway.call_json.side_effect = GatewayError(503, "unavailable")
        with self.assertRaises(GatewayError):
            self.client.stat("flaky.txt")
        self.gateway.call_json.side_effect = None
        self.gateway.call_json.return_value = {"kind": "file", "size": 5}
        self.assertEqual(self.client.stat("flaky.txt"), {"kind": "file", "size": 5})

    def test_write_chunks_with_overwrite_then_append(self):
        from muse_drive.client import WRITE_CHUNK_SIZE

        self.gateway.call_json.return_value = {"ok": True}
        payload = b"x" * (WRITE_CHUNK_SIZE + 10)
        self.client.write_file("big.bin", payload)

        bodies = [c.kwargs["body"] for c in self.gateway.call_json.call_args_list]
        self.assertEqual(len(bodies), 2)
        self.assertTrue(bodies[0]["overwrite"])
        self.assertFalse(bodies[0]["append"])
        self.assertFalse(bodies[1]["overwrite"])
        self.assertTrue(bodies[1]["append"])
        self.assertEqual(bodies[0]["path"], "workspace/big.bin")

    def test_reads_use_large_windows(self):
        import base64

        from muse_drive.client import READ_CHUNK_SIZE

        size = 3 * READ_CHUNK_SIZE + 5
        bodies = []

        def fake_call(method, body):
            if method == "fs.stat":
                return {"kind": "file", "size": size}
            bodies.append(body)
            off, n = body["offset"], min(body["len"], size - body["offset"])
            return {"data_base64": base64.b64encode(b"z" * n).decode(),
                    "eof": off + n >= size}

        self.gateway.call_json.side_effect = fake_call
        data = self.client.read_file("big.bin")
        self.assertEqual(len(data), size)
        self.assertEqual(len(bodies), 4)
        self.assertTrue(all(b["len"] <= READ_CHUNK_SIZE for b in bodies))
        self.assertEqual(bodies[0]["len"], READ_CHUNK_SIZE)


if __name__ == "__main__":
    unittest.main()
