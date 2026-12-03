# CalcTranslator Chrome Browser Bridge 0.3.2

This Manifest V3 extension connects directly to CalcTranslator's loopback WebSocket server. **No Native Messaging host, EXE, PyInstaller build, or registry registration is used.**

## Install
1. Open `chrome://extensions`.
2. Enable Developer mode.
3. Choose **Load unpacked** and select this `browser-extension` folder.
4. Keep Chrome running. In CalcTranslator choose **Google Browser Advanced (Chrome)**.

## Connection behavior
CalcTranslator opens a temporary listener on `127.0.0.1:43127` only while a translation request is being processed. The extension first checks `http://127.0.0.1:43127/health` and opens the WebSocket only after the listener responds. When CalcTranslator is idle, failed health checks are silently retried; the extension no longer makes repeated WebSocket attempts against a closed port, which avoids the expected `net::ERR_CONNECTION_REFUSED` console noise. A 30-second alarm wakes the MV3 service worker as a fallback.

The health endpoint is provided by CalcTranslator 0.5.22 or newer. With older CalcTranslator Python code, the extension will remain in its waiting state because `/health` is not implemented.

## Security and limitations
- The Python listener binds only to `127.0.0.1`, not LAN interfaces.
- Both the health endpoint and WebSocket handshake validate the exact Chrome extension Origin; the WebSocket also requires the shared bridge token.
- The loopback port is fixed at 43127; if occupied, translation reports a clear error.
- Google Translate page selectors may change. This provider automates the website and cannot guarantee a particular internal Google model.
