function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }
function sourceBox() {
  return document.querySelector('textarea[aria-label*="Source text"], textarea[aria-label*="원문"], textarea[aria-label*="소스 텍스트"]') || document.querySelector('textarea');
}
function outputText() {
  const selectors = ['.ryNqvb', '[data-language-to-translate-into] .ryNqvb', 'c-wiz [jsname="W297wb"]'];
  for (const s of selectors) {
    const nodes = [...document.querySelectorAll(s)];
    const text = nodes.map(n => (n.innerText || n.textContent || '').trim()).filter(Boolean).join('\n');
    if (text) return text;
  }
  return '';
}
async function translate(text) {
  const box = sourceBox();
  if (!box) throw new Error('Google Translate source input was not found. Open translate.google.com and check that the page is fully loaded.');
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set;
  if (setter) setter.call(box, text); else box.value = text;
  box.dispatchEvent(new Event('input', {bubbles:true}));
  box.dispatchEvent(new Event('change', {bubbles:true}));
  const deadline = Date.now() + 90000;
  let last = '';
  while (Date.now() < deadline) {
    await sleep(300);
    const current = outputText();
    if (current && current !== last) {
      last = current;
      // Wait for the output to stabilize across two polls.
      await sleep(700);
      const stable = outputText();
      if (stable && stable === current) return stable;
    }
  }
  throw new Error('Timed out waiting for Google Translate output. The page layout or selectors may have changed.');
}
browser.runtime.onMessage.addListener(msg => {
  if (!msg || msg.type !== 'translate') return;
  return translate(msg.text).then(text => ({ok:true, text})).catch(e => ({ok:false, error:String(e)}));
});
