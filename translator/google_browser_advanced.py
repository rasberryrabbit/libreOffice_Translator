"""Google Translate page automation through the CalcTranslator Firefox bridge."""
import json
import socket
import uuid
from .base import Translator, TranslationError

class GoogleBrowserAdvancedTranslator(Translator):
    HOST = "127.0.0.1"
    PORT = 43127
    TIMEOUT = 180

    def translate(self, text):
        request = {"id": uuid.uuid4().hex, "type": "translate", "text": text,
                   "source": self.source_language or "auto",
                   "target": self.target_language or "KO"}
        try:
            with socket.create_connection((self.HOST, self.PORT), timeout=5) as sock:
                sock.settimeout(self.TIMEOUT)
                stream = sock.makefile("rwb")
                stream.write((json.dumps(request, ensure_ascii=False) + "\\n").encode("utf-8"))
                stream.flush()
                line = stream.readline(4 * 1024 * 1024)
            if not line:
                raise TranslationError("Browser bridge closed without a response.")
            response = json.loads(line.decode("utf-8"))
        except (OSError, ValueError, UnicodeError) as exc:
            raise TranslationError("Firefox Browser Advanced bridge is unavailable. Start Firefox and enable the CalcTranslator extension. Details: %s" % exc)
        if response.get("id") != request["id"]:
            raise TranslationError("Browser bridge response ID mismatch.")
        if not response.get("ok"):
            raise TranslationError(response.get("error", "Google Translate page automation failed."))
        result = response.get("text", "").strip()
        if not result:
            raise TranslationError("Google Translate returned an empty result.")
        return result
