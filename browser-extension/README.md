# CalcTranslator Chrome Browser Bridge 0.3.4

This Manifest V3 extension connects directly to CalcTranslator's loopback WebSocket server. **No Native Messaging host, EXE, PyInstaller build, or registry registration is used.**

## Install
1. Open `chrome://extensions`.
2. Enable Developer mode.
3. Choose **Load unpacked** and select this `browser-extension` folder.
4. Keep Chrome running. In CalcTranslator choose **Google Browser Advanced (Chrome)**.

The extension sends a 20-second WebSocket heartbeat to keep the Manifest V3 service worker alive during long translations. When a translation begins, CalcTranslator opens a WebSocket listener on `127.0.0.1:43127`. The extension reconnects periodically and, when connected, opens/reuses Google Translate and relays the result.

## Security and limitations
- The Python listener binds only to `127.0.0.1`, not LAN interfaces.
- It accepts syntactically valid Chrome extension Origins (not ordinary website Origins) and requires the shared bridge token.
- The loopback port is fixed at 43127; if occupied, translation reports a clear error.
- Google Translate page selectors may change. The bridge clears the previous result before each request to avoid reusing stale output; it cannot guarantee a particular internal Google model.
