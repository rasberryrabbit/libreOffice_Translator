# -*- coding: utf-8 -*-
"""Real-socket bridge tests for the browser provider (0.5.31).

Until now the bridge transport was only ever exercised through faked
_serve_one calls. The selection-translation hang needed the real server: a
connection that accepts the request but never returns a result (frozen tab
renderer) used to keep the bridge alive with keepalives forever, because
the per-frame socket timeout cannot see keepalive traffic. These tests run
provider.translate() against a real loopback WebSocket server with a fake
chrome-extension client and pin down:

- the happy path delivers the reply through a genuine handshake,
- a keepalive-only connection errors out within the result-phase budget
  instead of hanging forever,
- a missing extension still raises the connect TimeoutError.

The fake client retries its connect for a few seconds because the server
socket only exists once translate() has started. Every test shrinks the
provider's connect TIMEOUT so a leftover server cannot hold port 43127
while the next test binds it.
"""
import base64
import json
import os
import socket
import struct
import threading
import time
import unittest
import unittest.mock as mock

from translator import google_browser_advanced as bridge
from translator.base import TranslationError
from translator.google_browser_advanced import GoogleBrowserAdvancedTranslator

_PORT = bridge.PORT
_ORIGIN = "chrome-extension://" + "a" * 32


def _client_send(sock, obj):
    """Send one masked WebSocket text frame, like Chrome's client would."""
    payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    mask = os.urandom(4)
    if len(payload) < 126:
        header = bytes((0x81, 0x80 | len(payload)))
    else:
        header = bytes((0x81, 0x80 | 126)) + struct.pack("!H", len(payload))
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    sock.sendall(header + mask + masked)


class FakeExtension(threading.Thread):
    """Plays the bridge extension: handshake, hello, read request, answer."""

    def __init__(self, reply_text="결과", behavior="reply", connect_window=4.0):
        super().__init__(daemon=True)
        self.reply_text = reply_text
        self.behavior = behavior
        self.connect_window = connect_window
        self.request = None
        self.error = None

    def _connect(self):
        """Connect once the server socket appears; refuse loudly after the window."""
        deadline = time.monotonic() + self.connect_window
        last = None
        while time.monotonic() < deadline:
            try:
                return socket.create_connection(("127.0.0.1", _PORT), timeout=2)
            except OSError as exc:
                last = exc
                time.sleep(0.05)
        raise last

    def run(self):
        try:
            sock = self._connect()
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            sock.sendall((
                "GET / HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                "Origin: %s\r\nSec-WebSocket-Key: %s\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
                % (_PORT, _ORIGIN, key)).encode("ascii"))
            self._read_http_response(sock)
            _client_send(sock, {"type": "hello", "token": bridge.BRIDGE_TOKEN})
            opcode, raw = bridge._read_frame(sock)
            self.request = json.loads(raw.decode("utf-8"))
            if self.behavior == "keepalive-only":
                deadline = time.monotonic() + 6.0
                while time.monotonic() < deadline and self.request:
                    try:
                        _client_send(sock, {"type": "keepalive"})
                    except Exception:
                        return  # server closed after its budget — expected
                    time.sleep(0.05)
                return
            time.sleep(0.15)
            _client_send(sock, {"id": self.request["id"], "ok": True,
                                "text": self.reply_text})
            # Stay connected briefly so the server can finish reading.
            time.sleep(0.3)
        except Exception as exc:  # surfaced by the assertions
            self.error = exc

    @staticmethod
    def _read_http_response(sock):
        data = bytearray()
        sock.settimeout(10)
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                raise ConnectionError("server closed before handshake")
            data.extend(chunk)
        return bytes(data)


class BridgeRoundTripTests(unittest.TestCase):
    # Small connect budget: every test's server must free port 43127 quickly.
    CONNECT_TIMEOUT = 5

    def _run_translate(self, provider, source_text="「テスト」です"):
        outcome = {}
        start = time.monotonic()

        def run():
            try:
                outcome["result"] = provider.translate(source_text)
            except Exception as exc:
                outcome["error"] = exc

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        return worker, outcome, start

    def test_real_socket_round_trip_delivers_the_result(self):
        provider = GoogleBrowserAdvancedTranslator("", "ja", "KO")
        provider.TIMEOUT = self.CONNECT_TIMEOUT
        client = FakeExtension(reply_text='"테스트"입니다')
        client.start()
        worker, outcome, start = self._run_translate(provider)
        worker.join(timeout=15)
        elapsed = time.monotonic() - start
        self.assertIsNone(client.error, str(client.error))
        self.assertIsNone(outcome.get("error"))
        self.assertEqual(outcome.get("result"), '"테스트"입니다')
        # The request the extension received carries the 0.5.30 ja conversion.
        self.assertEqual(client.request["text"], '"テスト"です')
        self.assertLess(elapsed, 10.0)
        worker.join(timeout=self.CONNECT_TIMEOUT + 6)

    def test_keepalive_only_connection_times_out_instead_of_hanging(self):
        # The 0.5.31 hang: the extension accepted the request and stayed
        # connected (keepalives every 20s kept the socket alive), but the
        # result never came. The result-phase budget must end the wait.
        provider = GoogleBrowserAdvancedTranslator("", "ja", "KO")
        provider.TIMEOUT = self.CONNECT_TIMEOUT
        client = FakeExtension(behavior="keepalive-only")
        client.start()
        with mock.patch.object(bridge, "result_phase_budget", lambda text: 1.5):
            worker, outcome, start = self._run_translate(provider)
            worker.join(timeout=15)
        elapsed = time.monotonic() - start
        self.assertIsNone(client.error, str(client.error))
        self.assertIsInstance(outcome.get("error"), TranslationError)
        self.assertIn("never", str(outcome.get("error")))
        self.assertLess(elapsed, 10.0, "the wait must stay bounded")
        worker.join(timeout=self.CONNECT_TIMEOUT + 6)

    def test_missing_extension_raises_connect_timeout(self):
        provider = GoogleBrowserAdvancedTranslator("", "ja", "KO")
        with mock.patch.object(provider, "TIMEOUT", 0.5):
            with self.assertRaisesRegex(TranslationError, "did not connect"):
                provider.translate("텍스트")


class ResultPhaseBudgetTests(unittest.TestCase):
    """0.5.32: the Advanced (Gemini) model streams long translations far past
    a fixed deadline — a ~1600-char request streams for 80-160s and the old
    fixed 90s content-script deadline killed the fetch mid-stream while the
    finished translation was still forming. All three budgets now scale with
    the request length and must keep the order content < background < office.
    """

    def _content_deadline(self, length):
        return 90 + ((length + 499) // 500) * 30

    def _background_bound(self, length):
        return self._content_deadline(length) + 30

    def test_budget_scales_with_request_length(self):
        cases = {
            0: 240.0,        # unchanged from the 0.5.31 flat budget
            500: 270.0,      # one step
            501: 300.0,      # the step boundary is inclusive
            1600: 360.0,     # the reported failing selection
            4500: 510.0,     # the largest single transport chunk
        }
        for length, expected in cases.items():
            self.assertEqual(bridge.result_phase_budget("x" * length), expected)

    def test_budget_ordering_covers_streaming(self):
        for length in (0, 1, 499, 500, 1600, 4500):
            content = self._content_deadline(length)
            background = self._background_bound(length)
            office = bridge.result_phase_budget("x" * length)
            self.assertLess(content, background,
                            "background must outlive the content script")
            self.assertLess(background, office,
                            "office must outlive the background bound")
        # The reported case: the content deadline must exceed the observed
        # 80-160s streaming time of a 1600-char request.
        self.assertGreater(self._content_deadline(1600), 160)


if __name__ == "__main__":
    unittest.main()
