const HOST = "org.example.calctranslator_bridge";
let port = null;
let tabId = null;
let queue = Promise.resolve();
function connectHost() {
  if (port) return;
  try {
    port = browser.runtime.connectNative(HOST);
    port.onMessage.addListener(msg => {
      if (!msg || msg.type !== "translate") return;
      queue = queue.then(() => handleTranslation(msg)).catch(err => reply(msg.id, false, "" + err));
    });
    port.onDisconnect.addListener(() => { port = null; });
  } catch (e) { port = null; }
}
function reply(id, ok, text, error) {
  if (!port) return;
  try { port.postMessage({id, ok, text: text || "", error: error || ""}); } catch (_) {}
}
async function getTab() {
  if (tabId !== null) {
    try { const t = await browser.tabs.get(tabId); if (t && t.url.startsWith("https://translate.google.com/")) return t; } catch (_) {}
    tabId = null;
  }
  const found = await browser.tabs.query({url: "https://translate.google.com/*"});
  if (found.length) tabId = found[0].id;
  else {
    const t = await browser.tabs.create({url:"https://translate.google.com/?sl=auto&tl=ko", active:false});
    tabId = t.id;
  }
  return await browser.tabs.get(tabId);
}
async function handleTranslation(msg) {
  const tab = await getTab();
  const url = `https://translate.google.com/?sl=${encodeURIComponent(msg.source || "auto")}&tl=${encodeURIComponent((msg.target || "KO").toLowerCase())}`;
  await new Promise(async resolve => {
    let done = false;
    const finish = () => { if (!done) { done = true; browser.tabs.onUpdated.removeListener(listener); resolve(); } };
    const listener = (id, info) => { if (id === tab.id && info.status === "complete") finish(); };
    browser.tabs.onUpdated.addListener(listener);
    await browser.tabs.update(tab.id, {url, active:false});
    setTimeout(finish, 12000);
  });
  await new Promise(resolve => setTimeout(resolve, 500));
  try {
    const result = await browser.tabs.sendMessage(tab.id, {type:"translate", id:msg.id, text:msg.text});
    if (result && result.ok) reply(msg.id, true, result.text);
    else reply(msg.id, false, "", result && result.error || "Google Translate page did not return a result.");
  } catch (e) { reply(msg.id, false, "", "Could not communicate with Google Translate tab: " + e); }
}
browser.runtime.onStartup.addListener(connectHost);
browser.runtime.onInstalled.addListener(connectHost);
connectHost();
