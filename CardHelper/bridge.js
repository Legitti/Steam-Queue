// The extension's only outbound destination is the paired loopback listener.
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.id !== chrome.runtime.id || sender.frameId !== 0 ||
      new URL(sender.url).origin !== "https://steamcommunity.com" ||
      !Number.isInteger(msg.port) || msg.port < 1024 || msg.port > 65535 ||
      !/^[a-f0-9]{48}$/.test(msg.token)) return;
  fetch(`http://127.0.0.1:${msg.port}/steamqueue/cards`, {
    method:"POST", credentials:"omit", redirect:"error", cache:"no-store",
    headers:{"Content-Type":"application/json","X-SteamQueue":msg.token},
    body:JSON.stringify(msg.data),signal:AbortSignal.timeout(8000)
  }).then(r => r.ok ? r.json() : null).then(reply).catch(() => reply(null));
  return true;
});
