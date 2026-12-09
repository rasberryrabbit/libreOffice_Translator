import base64
import hashlib
import json
import socket
import struct
import threading
import unittest
from unittest.mock import patch

from translator import create_translator
from translator.google_browser_advanced import (
    BRIDGE_TOKEN, GoogleBrowserAdvancedTranslator,
    _read_frame, _send_frame, _websocket_handshake, _serve_health_request,
    _is_allowed_extension_origin, _serve_one, PORT, HOST,
)


class BrowserAdvancedTests(unittest.TestCase):
    def test_factory_returns_browser_provider_without_api_key(self):
        obj = create_translator({"provider": "google_browser_advanced", "target_language": "KO"})
        self.assertIsInstance(obj, GoogleBrowserAdvancedTranslator)

    def test_send_and_read_masked_websocket_frame(self):
        left, right = socket.socketpair()
        try:
            payload = b'{"type":"hello"}'
            mask = b'1234'
            masked = bytes(v ^ mask[i % 4] for i, v in enumerate(payload))
            left.sendall(bytes((0x81, 0x80 | len(payload))) + mask + masked)
            opcode, result = _read_frame(right)
            self.assertEqual(opcode, 1)
            self.assertEqual(result, payload)
            _send_frame(right, payload)
            frame = left.recv(2 + len(payload))
            self.assertEqual(frame[:2], bytes((0x81, len(payload))))
            self.assertEqual(frame[2:], payload)
        finally:
            left.close(); right.close()

    def test_extension_origin_accepts_any_valid_chrome_extension_id(self):
        self.assertTrue(_is_allowed_extension_origin(
            "chrome-extension://abcdefghijklmnopabcdefghijklmnop"))
        self.assertTrue(_is_allowed_extension_origin(
            "chrome-extension://geknjkgbmakjmlpbbjhagdepimkeiodk"))

    def test_extension_origin_rejects_web_missing_and_malformed_origins(self):
        for origin in (None, "", "null", "https://example.com",
                       "chrome-extension://abcdefghijklmnopabcdefghijklmnopx",
                       "chrome-extension://abcdefghijklmnopabcdefghijklmn1"):
            self.assertFalse(_is_allowed_extension_origin(origin), origin)

    def test_handshake_accepts_valid_extension_origin_without_fixed_id(self):
        client, server = socket.socketpair()
        key = base64.b64encode(b'0123456789abcdef').decode()
        origin = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
        request = ("GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\n"
                   "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n"
                   "Origin: %s\r\n\r\n" % (key, origin)).encode()
        try:
            client.sendall(request)
            _websocket_handshake(server)
            response = client.recv(1024)
            expected = base64.b64encode(hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
            self.assertIn(expected, response)
        finally:
            client.close(); server.close()

    def test_handshake_rejects_non_extension_origin(self):
        client, server = socket.socketpair()
        request = ("GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\n"
                   "Connection: Upgrade\r\nSec-WebSocket-Key: abc\r\n"
                   "Origin: https://example.com\r\n\r\n").encode()
        try:
            client.sendall(request)
            with self.assertRaisesRegex(PermissionError, "Rejected WebSocket Origin"):
                _websocket_handshake(server)
        finally:
            client.close(); server.close()

    def test_health_endpoint_accepts_dynamic_extension_origin(self):
        client, server = socket.socketpair()
        origin = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
        try:
            self.assertTrue(_serve_health_request(
                server, "GET /health HTTP/1.1", {"origin": origin}))
            response = client.recv(1024)
            self.assertIn(b"HTTP/1.1 200 OK", response)
            self.assertIn(b"Access-Control-Allow-Origin: " + origin.encode("ascii"), response)
            self.assertTrue(response.endswith(b"ok"))
        finally:
            client.close(); server.close()

    def test_health_endpoint_rejects_other_and_missing_origins(self):
        for origin in ("https://example.com", None):
            client, server = socket.socketpair()
            try:
                self.assertTrue(_serve_health_request(
                    server, "GET /health HTTP/1.1", {"origin": origin} if origin else {}))
                self.assertIn(b"HTTP/1.1 403 Forbidden", client.recv(1024))
            finally:
                client.close(); server.close()

    @patch("translator.google_browser_advanced._serve_one")
    def test_translate_sends_request_and_returns_result(self, serve):
        serve.return_value = {"id": "rid", "ok": True, "text": "번역"}
        obj = GoogleBrowserAdvancedTranslator("", "ja", "KO")
        with patch("translator.google_browser_advanced.uuid.uuid4") as uid:
            uid.return_value.hex = "rid"
            self.assertEqual(obj.translate("こんにちは"), "번역")
        request = serve.call_args.args[0]
        self.assertEqual(request["text"], "こんにちは")
        self.assertEqual(request["id"], "rid")

    def test_loopback_server_round_trip(self):
        request = {"id": "roundtrip", "type": "translate", "text": "こんにちは", "source": "ja", "target": "KO"}
        result = {}
        def run_server():
            try:
                result["value"] = _serve_one(request, 5)
            except Exception as exc:
                result["error"] = exc
        thread = threading.Thread(target=run_server, daemon=True)
        thread.start()
        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            client.settimeout(5)
            for _ in range(50):
                try:
                    client.connect((HOST, PORT))
                    break
                except OSError:
                    import time; time.sleep(0.05)
            key = base64.b64encode(b'0123456789abcdef').decode()
            handshake = ("GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\n"
                         "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n"
                         "Origin: chrome-extension://geknjkgbmakjmlpbbjhagdepimkeiodk\r\n\r\n" % key).encode()
            client.sendall(handshake)
            data = b""
            while b"\r\n\r\n" not in data:
                data += client.recv(1024)
            def send_masked(payload):
                mask = b'abcd'
                masked = bytes(v ^ mask[i % 4] for i, v in enumerate(payload))
                client.sendall(bytes((0x81, 0x80 | len(payload))) + mask + masked)
            send_masked(json.dumps({"type":"hello", "token":BRIDGE_TOKEN}).encode())
            opcode, payload = _read_frame(client)
            self.assertEqual(opcode, 1)
            sent = json.loads(payload.decode())
            self.assertEqual(sent["id"], "roundtrip")
            send_masked(json.dumps({"type":"keepalive"}).encode())
            send_masked(json.dumps({"id":"roundtrip", "ok":True, "text":"안녕하세요"}).encode())
            thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(result["value"]["text"], "안녕하세요")
        finally:
            client.close()


    def test_health_probe_does_not_consume_websocket_connection(self):
        request = {"id": "health-roundtrip", "type": "translate", "text": "source", "source": "ja", "target": "KO"}
        result = {}
        def run_server():
            try:
                result["value"] = _serve_one(request, 5)
            except Exception as exc:
                result["error"] = exc
        thread = threading.Thread(target=run_server, daemon=True)
        thread.start()
        health = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        websocket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            health.settimeout(3)
            for _ in range(50):
                try:
                    health.connect((HOST, PORT))
                    break
                except OSError:
                    import time; time.sleep(0.05)
            health.sendall(("GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                            "Origin: chrome-extension://geknjkgbmakjmlpbbjhagdepimkeiodk\r\n\r\n").encode())
            health_response = health.recv(1024)
            self.assertIn(b"HTTP/1.1 200 OK", health_response)
            health.close()

            websocket.settimeout(3)
            websocket.connect((HOST, PORT))
            key = base64.b64encode(b'0123456789abcdef').decode()
            handshake = ("GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\n"
                         "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n"
                         "Origin: chrome-extension://geknjkgbmakjmlpbbjhagdepimkeiodk\r\n\r\n" % key).encode()
            websocket.sendall(handshake)
            data = b""
            while b"\r\n\r\n" not in data:
                data += websocket.recv(1024)
            def send_masked(payload):
                mask = b'abcd'
                masked = bytes(v ^ mask[i % 4] for i, v in enumerate(payload))
                websocket.sendall(bytes((0x81, 0x80 | len(payload))) + mask + masked)
            send_masked(json.dumps({"type": "hello", "token": BRIDGE_TOKEN}).encode())
            _opcode, payload = _read_frame(websocket)
            send_masked(json.dumps({"id": "health-roundtrip", "ok": True, "text": "ok"}).encode())
            thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(result["value"]["text"], "ok")
        finally:
            health.close(); websocket.close()

    @patch("translator.google_browser_advanced._serve_one")
    def test_translate_preserves_browser_linebreaks(self, serve):
        # 0.5.33: linebreaks survive the bridge (the caller converts them back
        # to literal "\n"); only spaces/tabs collapse, inside each line.
        serve.return_value = {"id": "rid", "ok": True,
                             "text": "「함정이라니? 이해할 수 없군.」\r\n골렘은 당혹스러워하는  듯하다.\n마치 속임수나 배신이라는 개념 자체가,\u2028그것에게는 아주 생소한 것인 양."}
        obj = GoogleBrowserAdvancedTranslator("", "ja", "KO")
        result = obj.translate("source")
        self.assertEqual(result, "「함정이라니? 이해할 수 없군.」\n골렘은 당혹스러워하는 듯하다.\n마치 속임수나 배신이라는 개념 자체가,\n그것에게는 아주 생소한 것인 양.")
        self.assertIn("\n", result)
        self.assertNotIn("\r", result)
        self.assertNotIn("\u2028", result)
        self.assertNotIn("  ", result)

    @patch("translator.google_browser_advanced._serve_one")
    def test_short_text_still_uses_one_request(self, serve):
        serve.return_value = {"id": "rid", "ok": True, "text": "번역"}
        obj = GoogleBrowserAdvancedTranslator("", "ja", "KO")
        self.assertEqual(obj.translate("こんにちは"), "번역")
        self.assertEqual(serve.call_count, 1)
        self.assertLessEqual(len(serve.call_args.args[0]["text"]), 4500)

    def test_empty_text_returns_empty_without_connecting(self):
        obj = GoogleBrowserAdvancedTranslator("", "ja", "KO")
        with patch("translator.google_browser_advanced._serve_one") as serve:
            self.assertEqual(obj.translate("   "), "")
            serve.assert_not_called()

    @patch("translator.google_browser_advanced._serve_one")
    def test_long_text_splits_at_space_boundaries_and_rejoins(self, serve):
        serve.side_effect = [
            {"id": "r0", "ok": True, "text": "첫 조각"},
            {"id": "r1", "ok": True, "text": "둘째 조각"},
            {"id": "r2", "ok": True, "text": "셋째 조각"},
        ]
        obj = GoogleBrowserAdvancedTranslator("", "en", "KO")
        source_text = "word " * 2400  # 12000 chars: beyond the Google UI input limit
        result = obj.translate(source_text)
        self.assertEqual(serve.call_count, 3)
        sent = "".join(call.args[0]["text"] for call in serve.call_args_list)
        self.assertEqual(sent, source_text)  # transport split never loses text
        for call in serve.call_args_list:
            self.assertLessEqual(len(call.args[0]["text"]), 4500)
        self.assertEqual(result, "첫 조각 둘째 조각 셋째 조각")

    @patch("translator.google_browser_advanced._serve_one")
    def test_long_cjk_text_splits_at_sentence_boundary_without_extra_space(self, serve):
        serve.side_effect = [
            {"id": "r0", "ok": True, "text": "첫문장이다."},
            {"id": "r1", "ok": True, "text": "둘째문장이다."},
        ]
        obj = GoogleBrowserAdvancedTranslator("", "ja", "KO")
        source_text = "あいうえお。" * 900  # 5400 chars, no ASCII spaces
        result = obj.translate(source_text)
        self.assertEqual(serve.call_count, 2)
        sent = "".join(call.args[0]["text"] for call in serve.call_args_list)
        self.assertEqual(sent, source_text)
        self.assertEqual(result, "첫문장이다.둘째문장이다.")

    def test_split_text_never_exceeds_the_limit(self):
        obj = GoogleBrowserAdvancedTranslator("", "ja", "KO")
        chunked, _joiners = obj._split_text("x" * 12000)
        self.assertTrue(all(len(chunk) <= 4500 for chunk in chunked))
        self.assertEqual("".join(chunked), "x" * 12000)

    def test_bridge_token_is_nonempty(self):
        self.assertTrue(BRIDGE_TOKEN)


if __name__ == "__main__":
    unittest.main()
