// CalcTranslator Browser Bridge content script (Google Translate automation).
//
// All waiting is event-driven (MutationObserver, 0.5.25). Hidden tabs throttle
// setTimeout to ~1 Hz and, after five minutes hidden, chained timers to once
// per minute — a sleep-polling loop would die in an inactive tab. DOM mutation
// events keep firing regardless of visibility, so a background Google
// Translate tab now behaves like a visible one. Timers remain only for
// debounce windows and deadlines, which are safe (single, non-chained).
(function () {
  // chrome.scripting.executeScript may inject this file into a tab that
  // already loaded the manifest content script (or after a retry). Register
  // the listener only once per isolated world.
  if (window.__calcTranslatorBridgeLoaded) return;
  window.__calcTranslatorBridgeLoaded = true;

  const OUTPUT_SELECTORS = ['.ryNqvb', '[data-language-to-translate-into] .ryNqvb', 'c-wiz [jsname="W297wb"]'];

  function sourceBox() {
    return document.querySelector('textarea[aria-label*="Source text"], textarea[aria-label*="원문"], textarea[aria-label*="소스 텍스트"]') || document.querySelector('textarea');
  }
  // Google Translate can temporarily retain the previous result after its input
  // changes. Never accept that stale text as the translation of the next cell.
  function normalizeSingleLine(value) {
    return String(value || '').replace(/[\s\u2028\u2029]+/g, ' ').trim();
  }
  function outputText() {
    for (const selector of OUTPUT_SELECTORS) {
      const nodes = [...document.querySelectorAll(selector)];
      const texts = [...new Set(nodes.map(n => normalizeSingleLine(n.innerText || n.textContent || '')).filter(Boolean))];
      if (texts.length) return texts.join(' ');
    }
    return '';
  }
  function setSource(box, value) {
    const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set;
    if (setter) setter.call(box, value); else box.value = value;
    box.dispatchEvent(new Event('input', {bubbles:true}));
    box.dispatchEvent(new Event('change', {bubbles:true}));
  }
  // Call back on every DOM change anywhere on the page. Output nodes can be
  // removed and re-created, so the observer watches the whole document.
  function watchMutations(callback) {
    const observer = new MutationObserver(callback);
    observer.observe(document.documentElement, {childList: true, subtree: true, characterData: true});
    return observer;
  }

  // Resolve once `evaluate()` keeps returning the same truthy value for a
  // whole quiet window of `quietMs`. Any change to the value restarts the
  // window (streaming output cannot be accepted mid-stream), while mutations
  // that do not change the value do not delay it. In a hidden tab the quiet
  // timer just fires later — the semantics stay correct.
  function waitForQuiet(evaluate, quietMs, timeoutMs, timeoutMessage) {
    return new Promise((resolve, reject) => {
      let quietTimer = null;
      let lastValue;
      const finish = (fn, value) => {
        observer.disconnect();
        if (quietTimer !== null) clearTimeout(quietTimer);
        clearTimeout(deadline);
        fn(value);
      };
      const deadline = setTimeout(() => finish(reject, new Error(timeoutMessage)), timeoutMs);
      const evaluateOnce = () => {
        const value = evaluate();
        if (!value) {
          if (quietTimer !== null) { clearTimeout(quietTimer); quietTimer = null; }
          lastValue = undefined;
          return;
        }
        if (value !== lastValue) {
          if (quietTimer !== null) clearTimeout(quietTimer);
          lastValue = value;
          quietTimer = setTimeout(() => finish(resolve, value), quietMs);
        }
      };
      const observer = watchMutations(evaluateOnce);
      evaluateOnce();
    });
  }

  function waitForPreviousOutputToClear(box, timeoutMs = 10000) {
    return waitForQuiet(
      () => (box.value === '' && outputText() === '' ? true : undefined),
      450, timeoutMs, 'Google Translate did not clear the previous result.');
  }

  function waitForFreshResult(text, timeoutMs = 90000) {
    // A long Advanced (Gemini) translation streams token by token and can
    // pause longer than the short quiet window mid-stream — accepting then
    // would write a PARTIAL translation. Widen the quiet window for long
    // texts; the added seconds are negligible next to the stream itself.
    const quietMs = text.length > 1000 ? 2000 : 700;
    return waitForQuiet(() => {
      const box = sourceBox();
      // Do not accept output unless the source box still contains this
      // request. The comparison is whitespace-normalized (0.5.31): the
      // selection path feeds clipboard text whose line endings the UI may
      // normalize, and a raw comparison would then never match, stall the
      // quiet window, and burn the whole timeout on every request.
      if (!box || normalizeSingleLine(box.value) !== normalizeSingleLine(text)) return undefined;
      return outputText() || undefined;
    }, quietMs, timeoutMs,
      'Timed out waiting for a fresh Google Translate result. The page layout or selectors may have changed.');
  }

  async function translate(text) {
    const box = sourceBox();
    if (!box) throw new Error('Google Translate source input was not found. Open translate.google.com and check that the page is fully loaded.');

    // Explicitly clear the old source/result first. This is important even when
    // two consecutive cells happen to translate to identical Korean text.
    setSource(box, '');
    await waitForPreviousOutputToClear(box);

    setSource(box, text);
    // The Advanced (Gemini) model streams long translations far past the old
    // fixed 90s deadline — a ~1600-char request streams for 80-160s, so the
    // fetch was killed mid-stream and the finished translation was never
    // collected (0.5.32). Budget 90s + 30s per 500 source characters, and
    // keep it below the background sendMessage bound and the office-side
    // result-phase budget, which use the same pacing.
    return await waitForFreshResult(
      text, 90000 + Math.ceil(text.length / 500) * 30000);
  }

  chrome.runtime.onMessage.addListener(msg => {
    if (!msg || msg.type !== 'translate') return;
    return translate(msg.text).then(text => ({id: msg.id, ok:true, text}))
      .catch(e => ({id: msg.id, ok:false, error:String(e)}));
  });
})();
