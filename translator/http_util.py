import json
import urllib.request
import urllib.error

from .base import TranslationError


def post_json(url, payload, headers=None, timeout=45):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request_headers = {"Content-Type": "application/json; charset=utf-8"}
    if headers:
        request_headers.update(headers)
    req = urllib.request.Request(url, data=body, headers=request_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise TranslationError("HTTP %s: %s" % (exc.code, detail[:1200]))
    except urllib.error.URLError as exc:
        raise TranslationError("Network error: %s" % exc)
    except (ValueError, UnicodeError) as exc:
        raise TranslationError("Invalid server response: %s" % exc)
