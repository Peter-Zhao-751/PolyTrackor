// Popup: load the two recordings, arm the shim, reload the game tab.
const TID = "7603aaeffa1989a649dfaa8e1804bed4481b49df233e377687d0669899566e52";
const GHOST_IDS = { optimized: -1, seed: -2 };
const $ = (id) => document.getElementById(id);

function wireFile(textId, fileId) {
  $(fileId).addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (f) $(textId).value = (await f.text()).trim();
  });
}
wireFile("opt", "optf");
wireFile("seed", "seedf");

$("arm").addEventListener("click", async () => {
  const ghosts = [
    { id: GHOST_IDS.optimized, nickname: "optimized", frames: parseInt($("optfr").value, 10), recording: $("opt").value.trim() },
    { id: GHOST_IDS.seed, nickname: "seed", frames: parseInt($("seedfr").value, 10), recording: $("seed").value.trim() },
  ].filter((g) => g.recording);
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  await chrome.tabs.sendMessage(tab.id, { __polytrackor: "config", armed: true, trackId: TID, ghosts });
  chrome.tabs.reload(tab.id);
});
