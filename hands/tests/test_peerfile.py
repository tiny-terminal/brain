"""Tests for hands/lib/teeny_hands/peerfile.py."""
from __future__ import annotations

import errno
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands import hand, peerfile

_HANDLE = re.compile(r"^[A-Za-z0-9_]{2,20}$")


def _parse_handle(raw: str) -> str:
    cleaned = raw.removeprefix("@")
    if not _HANDLE.fullmatch(cleaned):
        raise hand.HandError("invalid handle")
    return cleaned


class PeerfileTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "brain").mkdir()
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_names_handles_utf8_bom_invalid_bytes_and_sanitizes_skipped_controls(self) -> None:
        target = self.root / "brain" / "x-peers.txt"
        target.write_bytes(b"\xef\xbb\xbf@Alice # lead\n@alice\nbad\x1b[31m\xffname\n@Bob_2\n")
        kept, skipped = peerfile.names("brain/x-peers.txt", _parse_handle)
        self.assertEqual(kept, ["Alice", "Bob_2"])
        self.assertEqual(len(skipped), 1)
        self.assertNotIn("\x1b", skipped[0])
        skipped[0].encode("utf-8")

    def test_names_refuses_traversal_symlinks_fifos_and_directories_without_raising_or_blocking(self) -> None:
        outside_dir = Path(self.tmp.name).parent / f"peer_dir_{os.getpid()}"
        outside_dir.mkdir(exist_ok=True)
        outside = outside_dir / "outside.txt"
        outside.write_text("secret_user\n", encoding="utf-8")
        try:
            link = self.root / "brain" / "linked-peers.txt"
            link.symlink_to(outside)
            dir_link = self.root / "linked_brain"
            dir_link.symlink_to(outside_dir)
            fifo = self.root / "brain" / "fifo-peers.txt"
            os.mkfifo(fifo)
            self.assertEqual(peerfile.names("brain/linked-peers.txt", _parse_handle), ([], []))
            self.assertEqual(peerfile.names("linked_brain/outside.txt", _parse_handle), ([], []))
            self.assertEqual(peerfile.names("brain/fifo-peers.txt", _parse_handle), ([], []))
            self.assertEqual(peerfile.names("../" + outside_dir.name + "/outside.txt", _parse_handle), ([], []))
            self.assertEqual(peerfile.names(str(outside), _parse_handle), ([], []))
            self.assertEqual(peerfile.names("brain", _parse_handle), ([], []))
        finally:
            outside.unlink(missing_ok=True)
            outside_dir.rmdir()

    def test_names_reads_through_search_only_directories(self) -> None:
        target = self.root / "brain" / "x-peers.txt"
        target.write_text("@Alice\n", encoding="utf-8")
        brain_dir = self.root / "brain"
        orig_mode = brain_dir.stat().st_mode & 0o777
        os.chmod(brain_dir, 0o111)
        try:
            # Verify the directory open uses O_PATH/O_SEARCH when available and succeeds on execute-only dirs
            flags_seen: list[int] = []
            real_open = os.open

            def spy_open(path, flags, *args, **kwargs):
                flags_seen.append(flags)
                return real_open(path, flags, *args, **kwargs)

            with mock.patch("teeny_hands.peerfile.os.open", side_effect=spy_open):
                kept, skipped = peerfile.names("brain/x-peers.txt", _parse_handle)
            self.assertEqual((kept, skipped), (["Alice"], []))
            if hasattr(os, "O_PATH"):
                self.assertTrue(flags_seen[0] & os.O_PATH)
                self.assertTrue(flags_seen[1] & os.O_PATH)
                self.assertFalse(flags_seen[2] & os.O_PATH)
        finally:
            os.chmod(brain_dir, orig_mode)

    def test_names_propagates_permission_and_io_errors(self) -> None:
        target = self.root / "brain" / "x-peers.txt"
        target.write_text("@Alice\n", encoding="utf-8")
        real_open = os.open

        def eacces_on_file(path, flags, *args, **kwargs):
            if str(path) == "x-peers.txt":
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return real_open(path, flags, *args, **kwargs)

        with mock.patch("teeny_hands.peerfile.os.open", side_effect=eacces_on_file):
            with self.assertRaises(PermissionError):
                peerfile.names("brain/x-peers.txt", _parse_handle)

        def eio_on_read(fd, size):
            raise OSError(errno.EIO, "Input/output error")

        with mock.patch("teeny_hands.peerfile.os.read", side_effect=eio_on_read):
            with self.assertRaises(OSError) as ctx:
                peerfile.names("brain/x-peers.txt", _parse_handle)
            self.assertEqual(ctx.exception.errno, errno.EIO)


if __name__ == "__main__":
    unittest.main()
