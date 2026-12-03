const BRIDGE_URL = "ws://127.0.0.1:43127/";
const HEALTH_URL = "http://127.0.0.1:43127/health";
const BRIDGE_TOKEN = "ct-bridge-0.5.20-91e7c4a2b6d8305f";
let bridgeSocket = null;
let translateTabId = null;
let probeTimer = null;
let keepAliveTimer = null;
let probeInFlight = false;
let queue = Promise.resolve();

// Do not open a WebSocket blindly at extension startup. Chrome logs
// ERR_CONNECTION_REFUSED for that attempt when CalcTranslator has not started
// its temporary listener yet. The lightweight health request fails quietly.
function scheduleProbe(delay = 1200) {
  if (probeTimer !== null) clearTimeout(probeTimer);
  probeTimer = setTimeout(() => {
    probeTimer = null;
    probeAndConnect();
  }, delay);
}

async function probeAndConnect() {
  if (bridgeSocket && (bridgeSocket.readyState === WebSocket.OPEN || bridgeSocket.readyState === WebSocket.CONNECTING)) return;
  if (probeInFlight) return;
  probeInFlight = true;
  try {
    const response = await fetch(HEALTH_URL, {method: "GET", cache: "no-store", credentials: "omit"});
    if (!response.ok) throw new Error("Bridge health check returned HTTP " + response.status);
    connectBridge();
  } catch (_) {
    // No listener is expected when CalcTranslator is idle. Retry silently.
    scheduleProbe(1200);
  } finally {
    probeInFlight = false;
  }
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
      scheduleProbe(1200);
    });
    ws.addEventListener("error", () => { try { ws.close(); } catch (_) {} });
  } catch (_) {
    if (bridgeSocket === null) scheduleProbe(2000);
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

async function handleTranslation(msg) {
  const tab = await getTranslateTab();
  const source = msg.source || "auto";
  const target = (msg.target || "KO").toLowerCase();
  const url = `https://translate.google.com/?sl=${encodeURIComponent(source)}&tl=${encodeURIComponent(target)}`;
  if (!tab.url?.startsWith(url)) {
    await chrome.tabs.update(tab.id, {url, active: true});
    await waitForTabLoad(tab.id);
  } else if (tab.status !== "complete") await waitForTabLoad(tab.id);
  let lastError;
  for (let attempt = 0; attempt < 10; attempt++) {
    try {
      const result = await chrome.tabs.sendMessage(tab.id, {type: "translate", id: msg.id, text: msg.text});
      sendReply(msg.id, !!(result?.ok && result.text), result?.text || "", result?.error || "Google Translate returned no text.");
      return;
    } catch (err) {
      lastError = err;
      await new Promise(resolve => setTimeout(resolve, 500));
    }
  }
  sendReply(msg.id, false, "", "Could not contact Google Translate content script: " + lastError);
}

chrome.tabs.onRemoved.addListener(id => { if (id === translateTabId) translateTabId = null; });
chrome.runtime.onStartup.addListener(probeAndConnect);
chrome.runtime.onInstalled.addListener(probeAndConnect);
// Alarms wake a dormant MV3 service worker while CalcTranslator is waiting for
// the bridge to become available. The provider's connection window is 50 sec.
chrome.alarms.create("calctranslator-reconnect", {periodInMinutes: 0.5});
chrome.alarms.onAlarm.addListener(alarm => { if (alarm.name === "calctranslator-reconnect") probeAndConnect(); });
probeAndConnect();
