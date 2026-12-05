# CalcTranslator Chrome Browser Bridge 0.3.6

This Manifest V3 extension connects directly to CalcTranslator's loopback WebSocket server. **No Native Messaging host, EXE, PyInstaller build, or registry registration is used.**

## Install
1. Open `chrome://extensions`.
2. Enable Developer mode.
3. Choose **Load unpacked** and select this `browser-extension` folder.
4. Keep Chrome running. In CalcTranslator choose **Google Browser Advanced (Chrome)**.

The extension sends a 20-second WebSocket heartbeat to keep the Manifest V3 service worker alive during long translations. When a translation begins, CalcTranslator opens a WebSocket listener on `127.0.0.1:43127`. The extension reconnects periodically and, when connected, opens/reuses Google Translate and relays the result.

Since 0.3.5 the Google Translate page automation waits on DOM mutations (MutationObserver) instead of timer polling, so it completes translations even when the tab is an inactive background tab (Chrome throttles background-tab timers to about once per second, and to once per minute after five minutes hidden). The bridge also reloads a tab discarded by Memory Saver and injects the content script into tabs that were opened before the extension was enabled.

Since 0.3.6 every translate message from CalcTranslator raises the Google Translate page before the request runs: the tab becomes the active tab of its browser window and the window is focused, so the page is visible even when Chrome sits behind LibreOffice or is minimized. The window focus step is skipped when the window already has focus.

## Security and limitations
- The Python listener binds only to `127.0.0.1`, not LAN interfaces.
- It accepts syntactically valid Chrome extension Origins (not ordinary website Origins) and requires the shared bridge token.
- The loopback port is fixed at 43127; if occupied, translation reports a clear error.
- Google Translate page selectors may change. The bridge clears the previous result before each request to avoid reusing stale output; it cannot guarantee a particular internal Google model.
