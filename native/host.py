"""Firefox Native Messaging host + loopback bridge for LibreOffice.

The host is launched by Firefox. CalcTranslator connects only to 127.0.0.1.
Native messaging uses Firefox's 4-byte little-endian length framing.
"""
import json, socket, struct, sys, threading, uuid

HOST, PORT = "127.0.0.1", 43127
write_lock = threading.Lock()
pending = {}
pending_lock = threading.Lock()

def read_native():
    raw = sys.stdin.buffer.read(4)
    if len(raw) != 4: return None
    size = struct.unpack("<I", raw)[0]
    if size <= 0 or size > 8 * 1024 * 1024: return None
    data = sys.stdin.buffer.read(size)
    if len(data) != size: return None
    return json.loads(data.decode("utf-8"))

def send_native(obj):
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    with write_lock:
        sys.stdout.buffer.write(struct.pack("<I", len(data)) + data)
        sys.stdout.buffer.flush()

def native_reader():
    while True:
        try: msg = read_native()
        except Exception: break
        if msg is None: break
        rid = msg.get("id")
        with pending_lock: event = pending.get(rid)
        if event:
            event["response"] = msg
            event["event"].set()

def client(conn):
    with conn:
        f = conn.makefile("rwb")
        while True:
            line = f.readline(4 * 1024 * 1024)
            if not line: return
            try:
                req = json.loads(line.decode("utf-8"))
                if req.get("type") != "translate" or not isinstance(req.get("text"), str):
                    raise ValueError("Invalid request schema")
                rid = req.get("id") or uuid.uuid4().hex
                slot = {"event": threading.Event(), "response": None}
                with pending_lock: pending[rid] = slot
                send_native({"type":"translate", "id":rid, "text":req["text"],
                             "source":req.get("source","auto"), "target":req.get("target","KO")})
                if not slot["event"].wait(180):
                    raise TimeoutError("Firefox translation timed out")
                result = slot["response"]
                f.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8")); f.flush()
            except Exception as exc:
                rid = locals().get("rid", "")
                f.write((json.dumps({"id":rid,"ok":False,"error":str(exc)}, ensure_ascii=False)+"\n").encode("utf-8")); f.flush()
            finally:
                with pending_lock: pending.pop(locals().get("rid", ""), None)

def main():
    threading.Thread(target=native_reader, daemon=True).start()
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT)); server.listen(8)
    while True:
        conn, _ = server.accept()
        threading.Thread(target=client, args=(conn,), daemon=True).start()

if __name__ == "__main__": main()
