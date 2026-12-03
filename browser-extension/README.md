# CalcTranslator Browser Bridge (Firefox)

This is a companion Firefox extension for the `Google Browser Advanced (Firefox)` provider.
It uses the Google Translate website in Firefox; it does **not** call a documented Gemini API.
The Google page's selected model/feature is controlled by Google and may change independently.

## Install (Windows)
1. Build `native\\host.py` using `native\\build_host.bat` (Python + pip required; PyInstaller is installed by the script).
2. Run PowerShell as the current user (no administrator rights required):
   `powershell -ExecutionPolicy Bypass -File native\\install_host.ps1`
3. In Firefox, open `about:debugging#/runtime/this-firefox`, choose **Load Temporary Add-on**, and select `browser-extension\\manifest.json`.
4. Open `https://translate.google.com/`, sign in if needed, and select Google's Advanced mode in the page if the account/UI offers it.
5. In CalcTranslator settings choose **Google Browser Advanced (Firefox)**.

For permanent use, the XPI must be signed by Mozilla or installed under an appropriate managed Firefox policy. The included manifest uses a stable extension ID so the native-host allowlist matches it.

## Architecture
Firefox launches the native host using Native Messaging. The host bridges requests from the local CalcTranslator process on `127.0.0.1:43127` to the extension over Native Messaging. The host contains no translation logic.

## Limitations / security
- Google Translate's DOM is not a stable public API. Selector changes can break extraction; the provider reports a clear error instead of silently returning empty output.
- This prototype uses a loopback TCP listener on port 43127. It binds only to `127.0.0.1`, but another local process can attempt to connect; do not expose the port through firewall forwarding or run untrusted local software.
- The provider does not verify that Google's Advanced/Gemini mode is actually active. The extension preserves the page's Google account/session but currently navigates the dedicated tab to the requested language pair.
- Keep the Firefox extension enabled and Firefox running while translating.
