"""Safety regression tests for teeny_hands.deploy.publish."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands import hand
from teeny_hands.deploy import publish


class DeployPublishSafetyTest(unittest.TestCase):
    def _with_root(self, root: Path):
        old_root = os.environ.get("TEENY_ROOT")
        os.environ["TEENY_ROOT"] = str(root)
        hand._ENV_CACHE = None

        def restore():
            if old_root is None:
                os.environ.pop("TEENY_ROOT", None)
            else:
                os.environ["TEENY_ROOT"] = old_root
            hand._ENV_CACHE = None

        self.addCleanup(restore)

    def test_domain_rejects_malformed_labels_ips_and_localhost(self):
        for bad in (".example.com", "example.com.", "a..b.com", "-bad.com", "bad-.com",
                    "127.0.0.1", "127.1", "localhost", "foo.localhost", "singlelabel"):
            with self.subTest(domain=bad):
                with mock.patch("teeny_hands.hand.setting", return_value=bad):
                    with self.assertRaises(hand.HandError):
                        publish.domain()
        for good in ("teeny.enamakel.com", "sub.example.co.uk", "site.xn--p1ai"):
            with self.subTest(domain=good):
                with mock.patch("teeny_hands.hand.setting", return_value=good):
                    self.assertEqual(publish.domain(), good)

    def test_unpublish_refuses_symlink_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sites = root / "state" / "sites"
            sites.mkdir(parents=True)
            outside = root / "outside"
            outside.mkdir()
            (outside / "keep.txt").write_text("precious")
            (sites / "mysite").symlink_to(outside)
            self._with_root(root)
            with self.assertRaises(hand.Refused):
                publish.unpublish("mysite", "take down")
            self.assertTrue((outside / "keep.txt").exists())

    def test_unpublish_validates_domain_before_deleting_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            live = root / "state" / "sites" / "mysite"
            live.mkdir(parents=True)
            (live / "index.html").write_text("<h1>hi</h1>")
            self._with_root(root)
            with mock.patch("teeny_hands.hand.setting", side_effect=lambda k, d=None: "example.com." if k == "DEPLOY_DOMAIN" else d):
                with self.assertRaises(hand.HandError):
                    publish.unpublish("mysite", "take down")
            self.assertTrue((live / "index.html").exists())

    def test_unpublish_waits_for_deploy_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            live = root / "state" / "sites" / "mysite"
            live.mkdir(parents=True)
            (live / "index.html").write_text("<h1>hi</h1>")
            self._with_root(root)
            finished = threading.Event()
            err: list[BaseException] = []

            def worker():
                try:
                    publish.unpublish("mysite", "after lock")
                except BaseException as exc:
                    err.append(exc)
                finally:
                    finished.set()

            with hand.lock("deploy"):
                t = threading.Thread(target=worker)
                t.start()
                time.sleep(0.15)
                self.assertFalse(finished.is_set(), "unpublish must block while deploy lock is held")
                self.assertTrue((live / "index.html").exists())
            t.join(timeout=5)
            self.assertTrue(finished.is_set())
            self.assertEqual(err, [])
            self.assertFalse(live.exists())

    def test_publish_unlinks_dangling_and_target_staging_symlinks_safely(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "secrets").mkdir()
            (root / "secrets" / "teeny.env").write_text("DEPLOY=1\nDRY_RUN=0\n")
            wb = root / "state" / "workbench" / "job1"
            (wb / "site").mkdir(parents=True)
            (wb / "site" / "index.html").write_text("<h1>hello</h1>")
            sites = root / "state" / "sites"
            sites.mkdir(parents=True)
            outside = root / "outside_dir"
            outside.mkdir()
            (outside / "keep.txt").write_text("safe")
            (sites / ".demo.new").symlink_to(root / "nonexistent_target")
            (sites / ".demo.old").symlink_to(outside)
            self._with_root(root)
            conn = hand.open_db(
                "CREATE TABLE IF NOT EXISTS build_jobs (id INTEGER PRIMARY KEY, kind TEXT, slug TEXT, workdir TEXT, status TEXT)"
            )
            try:
                with hand.transaction(conn):
                    conn.execute(
                        "INSERT INTO build_jobs (id, kind, slug, workdir, status) VALUES (1, 'site', 'demo', ?, 'shipped')",
                        ("state/workbench/job1",),
                    )
            finally:
                conn.close()
            res = publish.publish(1)
            self.assertEqual(res["published"]["site"], "demo")
            self.assertTrue((sites / "demo" / "index.html").exists())
            self.assertTrue((outside / "keep.txt").exists())


if __name__ == "__main__":
    unittest.main()
