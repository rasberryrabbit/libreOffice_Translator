"""Google Translate page automation over a loopback WebSocket.

CalcTranslator hosts the WebSocket endpoint itself; no Native Messaging host or
separate bridge executable is required. Chrome connects only to 127.0.0.1.
"""
import base64
import hashlib
import json
import re
import socket
import struct
import time
import uuid

from .base import Translator, TranslationError
from .text_utils import convert_japanese_corner_brackets

_LINEBREAK_RE = re.compile("\r\n|[\r\u2028\u2029\x0b\x0c\x85]")

HOST = "127.0.0.1"
PORT = 43127
# Overall budget for the result phase of one request (0.5.31). The per-frame
# socket timeout alone cannot bound the wait: the extension sends keepalives
# every 20 seconds, so a bridge that accepted the request but never answers
# (frozen tab renderer, wedged content script) would keep the socket alive
# forever. The budget turns a silent infinite wait into a clean error.
RESULT_PHASE_BASE_BUDGET = 240.0
# 0.5.32: the Advanced (Gemini) model STREAMS long translations, so the
# extension's own result deadline scales with the request (90s + 30s per 500
# chars — a ~1600-char request streams for 80-160s and the old fixed 90s
# content deadline killed the fetch mid-stream). The office budget mirrors
# that pacing with headroom, and must stay above the background's sendMessage
# bound (same pacing + 30s): content < background < office.
_RESULT_BUDGET_STEP = 30.0


def result_phase_budget(text):
    """240s + 30s per 500 source characters for one bridge request."""
    try:
        length = len(str(text))
    except Exception:
        length = 0
    return RESULT_PHASE_BASE_BUDGET + ((length + 499) // 500) * _RESULT_BUDGET_STEP
# The token is shared with the companion extension. Origin validation accepts
# Chrome extension origins generically so repackaging/publishing under a new ID
# does not require changing CalcTranslator. Non-extension and missing Origins
# are rejected; the token is still required after the WebSocket upgrade.
BRIDGE_TOKEN = "ct-bridge-0.5.20-91e7c4a2b6d8305f"
_EXTENSION_ORIGIN_RE = re.compile(r"\Achrome-extension://[a-p]{32}\Z")
MAX_MESSAGE = 4 * 1024 * 1024


def _is_allowed_extension_origin(origin):
    """Return True only for a syntactically valid Chrome extension Origin."""
    return isinstance(origin, str) and _EXTENSION_ORIGIN_RE.fullmatch(origin) is not None


def _recv_exact(sock, count):
    chunks = []
    remaining = count
    while remaining:
        chunk = sock.recv(remaining)
        if not chunk:
            raise ConnectionError("Chrome WebSocket disconnected")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _read_frame(sock):
    first, second = _recv_exact(sock, 2)
    fin, opcode = bool(first & 0x80), first & 0x0f
    masked = bool(second & 0x80)
    length = second & 0x7f
    if length == 126:
        length = struct.unpack("!H", _recv_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _recv_exact(sock, 8))[0]
    if length > MAX_MESSAGE:
        raise ValueError("WebSocket message exceeds size limit")
    mask = _recv_exact(sock, 4) if masked else b""
    payload = _recv_exact(sock, length) if length else b""
    if masked:
        payload = bytes(value ^ mask[i % 4] for i, value in enumerate(payload))
    if opcode == 0x8:
        raise ConnectionError("Chrome closed the WebSocket")
    if opcode == 0x9:
        _send_frame(sock, payload, opcode=0xA)
        return _read_frame(sock)
    if opcode not in (0x1, 0x2):
        return _read_frame(sock)
    if not fin:
        raise ValueError("Fragmented WebSocket messages are not supported")
    return opcode, payload


def _send_frame(sock, payload, opcode=0x1):
    payload = payload if isinstance(payload, bytes) else payload.encode("utf-8")
    length = len(payload)
    if length > MAX_MESSAGE:
        raise ValueError("WebSocket message exceeds size limit")
    if length < 126:
        header = bytes((0x80 | opcode, length))
    elif length <= 0xffff:
        header = bytes((0x80 | opcode, 126)) + struct.pack("!H", length)
    else:
        header = bytes((0x80 | opcode, 127)) + struct.pack("!Q", length)
    sock.sendall(header + payload)


def _read_http_request(conn):
    """Read and parse one small HTTP request header from a loopback client."""
    conn.settimeout(12)
    data = bytearray()
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(4096)
        if not chunk:
            raise ConnectionError("Incomplete HTTP request")
        data.extend(chunk)
        if len(data) > 16384:
            raise ValueError("HTTP request headers too large")
    header, remainder = bytes(data).split(b"\r\n\r\n", 1)
    lines = header.decode("latin-1").split("\r\n")
    request_line = lines[0]
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            headers[key.strip().lower()] = value.strip()
    return request_line, headers, remainder


def _websocket_handshake(conn, parsed_request=None):
    if parsed_request is None:
        parsed_request = _read_http_request(conn)
    request_line, headers, _remainder = parsed_request
    if not request_line.startswith("GET / "):
        raise ValueError("Invalid WebSocket request path")
    if not _is_allowed_extension_origin(headers.get("origin")):
        raise PermissionError("Rejected WebSocket Origin: a Chrome extension Origin is required")
    key = headers.get("sec-websocket-key")
    if not key or headers.get("upgrade", "").lower() != "websocket":
        raise ValueError("Invalid WebSocket handshake")
    accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()).decode("ascii")
    conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n" % accept).encode("ascii"))
    # The extension sends its first frame only after receiving the upgrade response.


def _serve_health_request(conn, request_line, headers):
    """Answer the extension's local availability probe without consuming the WS slot."""
    if not request_line.startswith("GET /health "):
        return False
    origin = headers.get("origin")
    if not _is_allowed_extension_origin(origin):
        conn.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        return True
    body = b"ok"
    response = (
        b"HTTP/1.1 200 OK\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"Cache-Control: no-store\r\n"
        + ("Access-Control-Allow-Origin: %s\r\n" % origin).encode("ascii")
        + ("Content-Length: %d\r\n" % len(body)).encode("ascii")
        + b"Connection: close\r\n\r\n"
        + body
    )
    conn.sendall(response)
    return True


def _serve_one(request, timeout):
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((HOST, PORT))
        server.listen(4)
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Chrome extension did not connect. Check that the CalcTranslator Bridge extension is enabled.")
            server.settimeout(remaining)
            try:
                conn, _ = server.accept()
            except socket.timeout:
                raise TimeoutError("Chrome extension did not connect. Check that the CalcTranslator Bridge extension is enabled.")
            with conn:
                parsed_request = _read_http_request(conn)
                request_line = parsed_request[0]
                if _serve_health_request(conn, request_line, parsed_request[1]):
                    continue
                _websocket_handshake(conn, parsed_request)
                conn.settimeout(12)
                opcode, raw = _read_frame(conn)
                hello = json.loads(raw.decode("utf-8"))
                if opcode != 0x1 or hello.get("type") != "hello" or hello.get("token") != BRIDGE_TOKEN:
                    raise PermissionError("Chrome extension authentication failed")
                _send_frame(conn, json.dumps(request, ensure_ascii=False))
                result_deadline = time.monotonic() + result_phase_budget(
                    request.get("text", ""))
                while True:
                    remaining = result_deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError(
                            "the extension accepted the request but never "
                            "returned a result (is the Google Translate tab "
                            "frozen or closed?)")
                    # The socket timeout must stay well above the extension's
                    # 20s keepalive gap — shrinking it with the remaining
                    # budget would fire mid-traffic once the budget runs low.
                    # The deadline itself is enforced by the check above, so
                    # the floor only adds up to 30s of overshoot.
                    conn.settimeout(min(180.0, max(30.0, remaining)))
                    opcode, raw = _read_frame(conn)
                    if opcode != 0x1:
                        continue
                    response = json.loads(raw.decode("utf-8"))
                    if response.get("type") == "keepalive":
                        continue
                    if response.get("id") == request["id"]:
                        return response
    finally:
        server.close()


class GoogleBrowserAdvancedTranslator(Translator):
    TIMEOUT = 50
    # Google Translate's web UI ignores input beyond roughly 5000 characters.
    # Split only at this transport limit (0.5.25); ordinary short cells are
    # still sent as one request to preserve cross-sentence context.
    MAX_CHUNK_CHARS = 4500

    @staticmethod
    def _split_text(text):
        """Transport-size splitting at the Google UI input limit (0.5.25).

        Mirrors the Google web provider's boundary choice (paragraph, sentence,
        or space boundary closest to the limit; hard split when none is close
        enough). Returns ``(chunks, joiners)``: ``joiners[i]`` separates the
        translations of ``chunks[i]`` and ``chunks[i + 1]`` — a space when the
        split fell after a space (Google strips trailing spaces, so joining
        with "" would merge words), and "" for sentence/newline boundaries
        where CJK needs no separator.
        """
        chunks, joiners, remaining = [], [], text
        while len(remaining) > GoogleBrowserAdvancedTranslator.MAX_CHUNK_CHARS:
            limit = GoogleBrowserAdvancedTranslator.MAX_CHUNK_CHARS
            candidates = [remaining.rfind("\n", 0, limit),
                          remaining.rfind("。", 0, limit),
                          remaining.rfind("！", 0, limit),
                          remaining.rfind("？", 0, limit),
                          remaining.rfind(".", 0, limit),
                          remaining.rfind("!", 0, limit),
                          remaining.rfind("?", 0, limit),
                          remaining.rfind(" ", 0, limit)]
            boundary = max(candidates)
            if boundary < int(limit * 0.55):
                boundary = limit
            else:
                boundary += 1
            if (0 < boundary < len(remaining)
                    and remaining[boundary - 1] == "…"
                    and remaining[boundary] == "…"):
                boundary -= 1
            chunks.append(remaining[:boundary])
            joiners.append(" " if boundary > 0 and remaining[boundary - 1] == " " else "")
            remaining = remaining[boundary:]
        if remaining or not chunks:
            chunks.append(remaining)
        return chunks, joiners

    def translate(self, text):
        text = convert_japanese_corner_brackets(str(text or ""),
                                                self.source_language)
        if not text.strip():
            return ""
        chunks, joiners = self._split_text(text)
        parts = []
        for index, chunk in enumerate(chunks):
            if index:
                parts.append(joiners[index - 1])
            request = {"id": uuid.uuid4().hex, "type": "translate", "text": chunk,
                       "source": self.source_language or "auto",
                       "target": self.target_language or "KO"}
            try:
                response = _serve_one(request, self.TIMEOUT)
            except (OSError, ValueError, UnicodeError, ConnectionError, PermissionError, TimeoutError) as exc:
                raise TranslationError("Chrome Browser Advanced bridge error: %s" % exc)
            if not response.get("ok"):
                raise TranslationError(response.get("error", "Google Translate page automation failed."))
            # Collapse runs of spaces/tabs inside each line, but keep the
            # linebreaks Google Translate returned: the caller converts them
            # back to literal "\\n" (restore_backslash_escapes). Flattening
            # everything with split()/join() removed every newline here.
            raw_text = _LINEBREAK_RE.sub("\n", str(response.get("text", "")))
            part = "\n".join(" ".join(line.split())
                            for line in raw_text.split("\n")).strip()
            if not part:
                raise TranslationError("Google Translate returned an empty result.")
            parts.append(part)
        return "".join(parts)
