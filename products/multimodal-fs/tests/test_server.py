"""Tests for the thin server block-translation & MCP wrapper layer (no mcp dependency)."""

import base64
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from multimodal_fs import reader, server  # noqa: E402
from multimodal_fs.access import FileAccess  # noqa: E402

_PNG_1X1 = base64.b64decode(
    b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGNgAAIAAAUAAen63NgAAAAASUVORK5CYII="
)


def _write_temp(suffix, data):
    fd, path = tempfile.mkstemp(suffix=suffix)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return path


class FakeFastMCP:
    def __init__(self, name):
        self.name = name
        self.tools = {}

    def tool(self):
        def decorator(fn):
            self.tools[fn.__name__] = fn
            return fn
        return decorator


class ReadFileBlocksTests(unittest.TestCase):
    def test_text_block(self):
        path = _write_temp(".txt", b"hello")
        self.addCleanup(os.remove, path)
        blocks = server.read_file_blocks(path)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["type"], "text")
        self.assertEqual(blocks[0]["text"], "hello")

    def test_image_block(self):
        path = _write_temp(".png", _PNG_1X1)
        self.addCleanup(os.remove, path)
        blocks = server.read_file_blocks(path)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["type"], "image")
        self.assertEqual(blocks[0]["mimeType"], "image/png")
        self.assertEqual(base64.b64decode(blocks[0]["data"]), _PNG_1X1)

    def test_binary_block(self):
        data = bytes([0x00, 0x01, 0xFF, 0x00])
        path = _write_temp(".dat", data)
        self.addCleanup(os.remove, path)
        blocks = server.read_file_blocks(path)
        self.assertEqual(blocks[0]["type"], "text")
        self.assertIn("Binary file", blocks[0]["text"])
        self.assertIn(str(len(data)), blocks[0]["text"])

    def test_missing_path_returns_error_block_not_raise(self):
        blocks = server.read_file_blocks("/no/such/path.xyz")
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["type"], "text")
        self.assertIn("Error", blocks[0]["text"])

    def test_truncated_pdf_surfaces_truncation_marker(self):
        fake_pdf = {
            "kind": "pdf",
            "pages": 5,
            "text": "abcde",
            "truncated": True,
        }
        with patch.object(reader, "read_path", return_value=fake_pdf):
            blocks = server.read_file_blocks("dummy.pdf")
        self.assertEqual(len(blocks), 1)
        self.assertIn("[TRUNCATED at 5 chars]", blocks[0]["text"])

    def test_build_server_degrades_gracefully_without_mcp(self):
        with tempfile.TemporaryDirectory() as tmp:
            access = FileAccess(tmp)
            self.addCleanup(access.close)
            with patch.object(server, "_MCP_AVAILABLE", False):
                with self.assertRaisesRegex(RuntimeError, "mcp"):
                    server.build_server(access)

    def test_build_server_registers_and_invokes_read_file_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "note.txt").write_text("hello mcp", encoding="utf-8")
            access = FileAccess(root)
            self.addCleanup(access.close)
            with patch.object(server, "_MCP_AVAILABLE", True), patch.object(
                server, "FastMCP", FakeFastMCP
            ):
                app = server.build_server(access)
                self.assertEqual(app.name, "multimodal-fs")
                self.assertIn("read_file", app.tools)
                blocks = app.tools["read_file"]("note.txt")
                self.assertEqual(blocks, [{"type": "text", "text": "hello mcp"}])


if __name__ == "__main__":
    unittest.main()
