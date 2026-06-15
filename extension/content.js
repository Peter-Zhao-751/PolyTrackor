// Isolated-world content script. Injects inject.js as a real <script> so it runs in the PAGE's main
// world (the `world: "MAIN"` manifest key isn't reliably honored across Chrome versions). This is the
// only place the wrappers can see the game's actual Worker / WebAssembly.
(function () {
  const s = document.createElement("script");
  s.src = chrome.runtime.getURL("inject.js");
  s.onload = () => s.remove();
  (document.head || document.documentElement).appendChild(s);
})();
