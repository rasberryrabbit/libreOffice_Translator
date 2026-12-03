function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }
function sourceBox() {
  return document.querySelector('textarea[aria-label*="Source text"], textarea[aria-label*="원문"], textarea[aria-label*="소스 텍스트"]') || document.querySelector('textarea');
}
// Google Translate can temporarily retain the previous result after its input
// changes. Never accept that stale text as the translation of the next cell.
function normalizeSingleLine(value) {
  return String(value || '').replace(/[\s\u2028\u2029]+/g, ' ').trim();
}
function outputText() {
  const selectors = ['.ryNqvb', '[data-language-to-translate-into] .ryNqvb', 'c-wiz [jsname="W297wb"]'];
  for (const selector of selectors) {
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
async function waitForPreviousOutputToClear(box, timeoutMs = 10000) {
  const deadline = Date.now() + timeoutMs;
  let emptySince = 0;
  while (Date.now() < deadline) {
    if (box.value === '' && outputText() === '') {
      if (!emptySince) emptySince = Date.now();
      // Require a sustained empty state so a transient DOM update is not enough.
      if (Date.now() - emptySince >= 450) return;
    } else {
      emptySince = 0;
    }
    await sleep(150);
  }
  throw new Error('Google Translate did not clear the previous result.');
}
async function translate(text) {
  const box = sourceBox();
  if (!box) throw new Error('Google Translate source input was not found. Open translate.google.com and check that the page is fully loaded.');

  // Explicitly clear the old source/result first. This is important even when
  // two consecutive cells happen to translate to identical Korean text.
  setSource(box, '');
  await waitForPreviousOutputToClear(box);

  setSource(box, text);
  const deadline = Date.now() + 90000;
  let last = '';
  let stableCount = 0;
  while (Date.now() < deadline) {
    await sleep(300);
    // Do not return output unless the source box still contains this request.
    if (box.value !== text) continue;
    const current = outputText();
    if (current && current === last) {
      stableCount += 1;
      if (stableCount >= 2) return current;
    } else {
      last = current;
      stableCount = 0;
    }
  }
  throw new Error('Timed out waiting for a fresh Google Translate result. The page layout or selectors may have changed.');
}
chrome.runtime.onMessage.addListener(msg => {
  if (!msg || msg.type !== 'translate') return;
  return translate(msg.text).then(text => ({id: msg.id, ok:true, text}))
    .catch(e => ({id: msg.id, ok:false, error:String(e)}));
});
