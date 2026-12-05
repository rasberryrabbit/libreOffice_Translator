const BRIDGE_URL = "ws://127.0.0.1:43127/";
const BRIDGE_TOKEN = "ct-bridge-0.5.20-91e7c4a2b6d8305f";
let bridgeSocket = null;
let translateTabId = null;
let reconnectTimer = null;
let keepAliveTimer = null;
let queue = Promise.resolve();

function scheduleReconnect(delay = 1500) {
  if (reconnectTimer !== null) clearTimeout(reconnectTimer);
  reconnectTimer = setTimeout(() => { reconnectTimer = null; connectBridge(); }, delay);
}

function connectBridge() {
  if (bridgeSocket && (bridgeSocket.readyState === WebSocket.OPEN || bridgeSocket.readyState === WebSocket.CONNECTING)) return;
  try {
    const ws = new WebSocket(BRIDGE_URL);
    bridgeSocket = ws;
    ws.addEventListener("open", () => {
      ws.send(JSON.stringify({type: "hello", token: BRIDGE_TOKEN}));
      if (keepAliveTimer !== null) clearInterval(keepAliveTimer);
      // Chrome 116+ keeps an MV3 service worker alive when WebSocket traffic
      // occurs at least once within the 30-second idle window.
      keepAliveTimer = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({type: "keepalive"}));
      }, 20000);
    });
    ws.addEventListener("message", event => {
      let msg;
      try { msg = JSON.parse(event.data); } catch (_) { return; }
      if (!msg || msg.type !== "translate") return;
      queue = queue.then(() => handleTranslation(msg))
        .catch(err => sendReply(msg.id, false, "", String(err)));
    });
    ws.addEventListener("close", () => {
      if (keepAliveTimer !== null) { clearInterval(keepAliveTimer); keepAliveTimer = null; }
      if (bridgeSocket === ws) bridgeSocket = null;
      scheduleReconnect(1200);
    });
    ws.addEventListener("error", () => { try { ws.close(); } catch (_) {} });
  } catch (err) {
    console.error("CalcTranslator WebSocket connection failed:", err);
    scheduleReconnect(2500);
  }
}

function sendReply(id, ok, text = "", error = "") {
  if (bridgeSocket?.readyState === WebSocket.OPEN) {
    bridgeSocket.send(JSON.stringify({id, ok, text, error}));
  }
}

async function getTranslateTab() {
  if (translateTabId !== null) {
    try {
      const tab = await chrome.tabs.get(translateTabId);
      if (tab?.url?.startsWith("https://translate.google.com/")) return tab;
    } catch (_) {}
    translateTabId = null;
  }
  const tabs = await chrome.tabs.query({url: "https://translate.google.com/*"});
  if (tabs.length) translateTabId = tabs[0].id;
  else {
    const tab = await chrome.tabs.create({url: "https://translate.google.com/?sl=auto&tl=ko", active: true});
    translateTabId = tab.id;
  }
  return await chrome.tabs.get(translateTabId);
}

async function waitForTabLoad(tabId, timeoutMs = 25000) {
  const tab = await chrome.tabs.get(tabId);
  if (tab.status === "complete") return;
  await new Promise((resolve, reject) => {
    let done = false;
    const timer = setTimeout(() => finish(new Error("Timed out loading Google Translate.")), timeoutMs);
    function finish(error) {
      if (done) return;
      done = true; clearTimeout(timer); chrome.tabs.onUpdated.removeListener(listener);
      error ? reject(error) : resolve();
    }
    function listener(id, info) { if (id === tabId && info.status === "complete") finish(); }
    chrome.tabs.onUpdated.addListener(listener);
  });
}

async function bringTranslateTabToFront(tab) {
  // Every translate message means CalcTranslator is waiting on the user's
  // behalf, so raise the Google Translate page (0.3.6): make it the active
  // tab of its window and focus that window. Activating the tab alone would
  // leave the page hidden behind LibreOffice or inside a minimized window.
  try { await chrome.tabs.update(tab.id, {active: true}); } catch (_) {}
  try {
    const win = await chrome.windows.get(tab.windowId);
    if (!win.focused) await chrome.windows.update(tab.windowId, {focused: true});
  } catch (_) {}
}

async function handleTranslation(msg) {
  const tab = await getTranslateTab();
  await bringTranslateTabToFront(tab);
  const source = msg.source || "auto";
  const target = (msg.target || "KO").toLowerCase();
  const url = `https://translate.google.com/?sl=${encodeURIComponent(source)}&tl=${encodeURIComponent(target)}`;
  if (!tab.url?.startsWith(url)) {
    // Navigating also revives a discarded tab, so no separate reload is needed.
    await chrome.tabs.update(tab.id, {url, active: true});
    await waitForTabLoad(tab.id);
  } else if (tab.discarded) {
    // Memory Saver can unload the tab while its URL still matches (0.5.25).
    // Nothing is running, so waiting for "complete" alone would hit the
    // 25-second timeout on every cell; reload the tab explicitly instead.
    await chrome.tabs.reload(tab.id);
    await waitForTabLoad(tab.id);
  } else if (tab.status !== "complete") await waitForTabLoad(tab.id);
  let lastError;
  for (let attempt = 0; attempt < 10; attempt++) {
    try {
      const result = await chrome.tabs.sendMessage(tab.id, {type: "translate", id: msg.id, text: msg.text});
      if (result?.id !== msg.id) {
        sendReply(msg.id, false, "", "Google Translate returned a response for a different request.");
        return;
      }
      sendReply(msg.id, !!(result?.ok && result.text), result?.text || "", result?.error || "Google Translate returned no text.");
      return;
    } catch (err) {
      lastError = err;
      // A tab opened before the extension was enabled never received the
      // content script, so retrying alone cannot succeed. Inject it directly;
      // the script is idempotent, so repeated injections are no-ops (0.5.25).
      try {
        await chrome.scripting.executeScript({target: {tabId: tab.id}, files: ["content/google_translate.js"]});
      } catch (_) {}
      await new Promise(resolve => setTimeout(resolve, 500));
    }
  }
  sendReply(msg.id, false, "", "Could not contact Google Translate content script: " + lastError);
}

chrome.tabs.onRemoved.addListener(id => { if (id === translateTabId) translateTabId = null; });
chrome.runtime.onStartup.addListener(connectBridge);
chrome.runtime.onInstalled.addListener(() => { connectBridge(); });
// Alarms wake a dormant MV3 service worker while CalcTranslator is waiting for
// the loopback server to appear. The provider allows a 50-second connect window.
chrome.alarms.create("calctranslator-reconnect", {periodInMinutes: 0.5});
chrome.alarms.onAlarm.addListener(alarm => { if (alarm.name === "calctranslator-reconnect") connectBridge(); });
connectBridge();
