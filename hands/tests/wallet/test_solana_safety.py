"""RPC URL validation, no-redirect, bounded reads, token integers, and compact-u16 shortvec."""

from __future__ import annotations

import http.server
import os
import threading
import unittest
from unittest import mock

from teeny_hands import hand
from teeny_hands.wallet import solana


class _Handler(http.server.BaseHTTPRequestHandler):
    mode = "redirect"

    def do_POST(self):
        length = int(self.headers.get("content-length") or 0)
        if length:
            self.rfile.read(length)
        if self.mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/leak")
            self.end_headers()
        elif self.mode == "oversized":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b" " * (solana.MAX_RPC_BYTES + 16))
        elif self.mode == "ok_json":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


class SolanaSafetyTest(unittest.TestCase):
    def test_rpc_url_rejects_unsafe_urls_without_leaking_key(self):
        secret = "super-secret-rpc-key-999"
        bad_urls = [
            f"http://rpc.example.com/?api-key={secret}",
            f"file://localhost/etc/passwd?api-key={secret}",
            f"ftp://127.0.0.1/?api-key={secret}",
            "https://",
            f"https://user:{secret}@rpc.example.com",
            f"http://127.0.0.1@evil.example/?api-key={secret}",
            f"https://rpc.example.com/?api-key={secret}#frag",
            f"https://rpc.example.com/bad path?api-key={secret}",
            "https://[bad-ipv6]/",
            "https://rpc.example.com:99999/",
        ]
        for url in bad_urls:
            with self.subTest(url=url), mock.patch.object(hand, "setting", return_value=url):
                with self.assertRaises(hand.HandError) as ctx:
                    solana.rpc_url("mainnet")
                self.assertNotIn(secret, str(ctx.exception))

    def test_rpc_url_accepts_https_with_api_key_query_and_loopback_http(self):
        for url in [
            "https://mainnet.helius-rpc.com/?api-key=abc123",
            "http://127.0.0.1:8899",
            "http://localhost:8899/?token=ok",
        ]:
            with self.subTest(url=url), mock.patch.object(hand, "setting", return_value=url):
                self.assertEqual(solana.rpc_url("mainnet"), url)

    def test_rpc_refuses_redirects_oversized_and_deep_json(self):
        srv = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)
        secret = "helius-secret-token"
        url = f"http://127.0.0.1:{port}/?api-key={secret}"
        for mode, expect in [("redirect", "HTTP 302"), ("oversized", "too large")]:
            _Handler.mode = mode
            with self.subTest(mode=mode), mock.patch.object(hand, "setting", return_value=url):
                with self.assertRaises(hand.HandError) as ctx:
                    solana.rpc("mainnet", "getSlot", [])
                self.assertIn(expect, str(ctx.exception))
                self.assertNotIn(secret, str(ctx.exception))

        _Handler.mode = "ok_json"
        with mock.patch.object(hand, "setting", return_value=url), mock.patch.object(
            solana.json, "loads", side_effect=RecursionError("max depth")
        ):
            with self.assertRaises(hand.HandError) as ctx:
                solana.rpc("mainnet", "getSlot", [])
            self.assertIn("RecursionError", str(ctx.exception))
            self.assertNotIn(secret, str(ctx.exception))

    def test_shortvec_rejects_above_u16_and_non_canonical_encodings(self):
        self.assertEqual(solana._shortvec(b"\x00", 0), (0, 1))
        self.assertEqual(solana._shortvec(b"\xff\xff\x03", 0), (65535, 3))
        for bad in (b"\x80\x00", b"\x80\x80\x00", b"\xff\xff\x04", b"\x80\x80\x80"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    solana._shortvec(bad, 0)

    def test_token_holding_rejects_negative_bool_and_non_ascii_amounts(self):
        for bad_amt in ("-5", True, "١٢٣", "12.5", "1_000"):
            fake = {"value": [{"pubkey": "acct1", "account": {"data": {"parsed": {"info": {"mint": "M", "tokenAmount": {"amount": bad_amt, "decimals": 6}}}}}}]}
            with self.subTest(bad_amt=bad_amt), mock.patch.object(solana, "rpc", return_value=fake):
                with self.assertRaises(hand.HandError):
                    solana.token_holding("mainnet", "owner", "M")
        fake_dec = {"value": [{"pubkey": "acct1", "account": {"data": {"parsed": {"info": {"mint": "M", "tokenAmount": {"amount": "10", "decimals": True}}}}}}]}
        with mock.patch.object(solana, "rpc", return_value=fake_dec):
            with self.assertRaises(hand.HandError):
                solana.token_holding("mainnet", "owner", "M")


if __name__ == "__main__":
    unittest.main()
