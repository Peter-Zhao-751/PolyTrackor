// PolyTrackor autoplayer (page world, injected by content.js, runs in all frames).
// Makes the bot DRIVE: when armed, swaps the player car's `carRecording: null` for our recording on
// the worker's CreateCar, so the physics worker drives that car off our frame-perfect inputs. Because
// the main thread still thinks it's a live car, it sends ControlCar (keyboard) messages the worker
// rejects on a recording car ("uncontrollable car") — so we also SWALLOW ControlCar for that car.
// Strictly NON-SUBMITTING: blocks any leaderboard POST.
(function () {
  const TAG = "[PolyTrackor]";
  const log = (...a) => { try { console.log(TAG, ...a); } catch (e) {} };
  const state = { armed: false, recording: null, hijackedCarId: null };
  let statusEl = null;
  const setStatus = (t) => { try { if (statusEl) statusEl.textContent = t; } catch (e) {} };

  // ── 1) Worker hook ────────────────────────────────────────────────────────────────────────────
  try {
    const P = window.Worker && window.Worker.prototype;
    if (P && P.postMessage && !P.__ptAuto) {
      const real = P.postMessage;
      Object.defineProperty(P, "postMessage", {
        configurable: true, writable: true,
        value: function (d) {
          try {
            const mt = d && d.messageType;
            if (state.armed && mt === 3 && d.carRecording == null && state.recording) {
              // CreateCar for the live player car -> drive our run instead.
              d.carRecording = state.recording;
              state.armed = false;
              state.hijackedCarId = d.carId;
              log("injected recording into player car (carId=" + d.carId + ") — bot is driving.");
              setStatus("🟢 Driving your run!");
            } else if (state.hijackedCarId != null && mt === 6 && d.carId === state.hijackedCarId) {
              // ControlCar to our recording car throws "uncontrollable car" — swallow it.
              return undefined;
            } else if (mt === 4 && d.carId === state.hijackedCarId) {
              // DeleteCar: run ended; stop swallowing.
              state.hijackedCarId = null;
              setStatus("Run finished. Re-arm for another.");
            }
          } catch (e) { log("inject error:", String(e)); }
          return real.apply(this, arguments);
        },
      });
      P.__ptAuto = 1;
      log("autoplayer worker-hook installed.");
    }
  } catch (e) { log("hook error:", String(e)); }

  // ── 2) Non-submitting guard: block leaderboard POSTs, fake a benign success ────────────────────
  const isUpload = (url, method) =>
    String(method || "GET").toUpperCase() === "POST" && /vps\.kodub\.com/.test(String(url || ""));
  try {
    const realFetch = window.fetch;
    if (realFetch && !realFetch.__ptAuto) {
      const wrap = function (input, init) {
        const url = typeof input === "string" ? input : (input && input.url);
        const method = (init && init.method) || (input && input.method);
        if (isUpload(url, method)) {
          log("blocked leaderboard POST (non-submitting):", String(url));
          return Promise.resolve(new Response('{"ok":true}', { status: 200, headers: { "Content-Type": "application/json" } }));
        }
        return realFetch.apply(this, arguments);
      };
      wrap.__ptAuto = 1;
      window.fetch = wrap;
    }
  } catch (e) {}
  try {
    const RX = window.XMLHttpRequest;
    if (RX && !RX.__ptAuto) {
      const Wrapped = class extends RX {
        open(m, u, ...rest) { this.__ptM = String(m).toUpperCase(); this.__ptU = u; return super.open(m, u, ...rest); }
        send(body) {
          if (isUpload(this.__ptU, this.__ptM)) {
            log("blocked leaderboard POST (XHR, non-submitting):", String(this.__ptU));
            Object.defineProperty(this, "readyState", { value: 4, configurable: true });
            Object.defineProperty(this, "status", { value: 200, configurable: true });
            Object.defineProperty(this, "responseText", { value: "", configurable: true });
            setTimeout(() => { try { this.onreadystatechange && this.onreadystatechange(); this.onload && this.onload(); } catch (e) {} }, 0);
            return;
          }
          return super.send(body);
        }
      };
      Wrapped.__ptAuto = 1;
      window.XMLHttpRequest = Wrapped;
    }
  } catch (e) {}

  // ── 3) In-page control panel (only in the game frame) — arms; YOU press Play ──────────────────
  function buildUI() {
    if (location.hostname.indexOf("app-polytrack") === -1) return;
    if (!document.body || document.getElementById("polytrackor-panel")) return;
    const box = document.createElement("div");
    box.id = "polytrackor-panel";
    box.style.cssText = "position:fixed;z-index:2147483647;right:10px;top:10px;width:240px;background:rgba(17,17,17,.92);color:#eee;font:12px system-ui;padding:10px;border-radius:8px;box-shadow:0 2px 12px rgba(0,0,0,.6)";
    box.innerHTML =
      '<div style="font-weight:bold;margin-bottom:6px">🤖 PolyTrackor bot</div>' +
      '<input id="pt-file" type="file" accept=".lv" style="width:100%;margin-bottom:6px">' +
      '<textarea id="pt-lv" placeholder="…or paste an .lv recording" style="width:100%;height:46px;box-sizing:border-box;margin-bottom:6px"></textarea>' +
      '<button id="pt-arm" style="width:100%;padding:7px;cursor:pointer">Arm bot</button>' +
      '<div id="pt-status" style="margin-top:6px;opacity:.85">1) Load a run &nbsp; 2) Arm &nbsp; 3) press Play</div>';
    document.body.appendChild(box);
    statusEl = box.querySelector("#pt-status");
    box.querySelector("#pt-file").addEventListener("change", async (e) => {
      const f = e.target.files[0];
      if (f) { box.querySelector("#pt-lv").value = (await f.text()).trim(); setStatus("Loaded " + f.name); }
    });
    box.querySelector("#pt-arm").addEventListener("click", () => {
      const lv = (box.querySelector("#pt-lv").value || "").trim();
      if (!lv) { setStatus("Paste or load an .lv first."); return; }
      state.recording = lv; state.armed = true; state.hijackedCarId = null;
      setStatus("Armed ✅ — now press the game's Play button.");
    });
    log("control panel injected.");
  }
  if (document.body) buildUI();
  document.addEventListener("DOMContentLoaded", buildUI);
  let tries = 0;
  const iv = setInterval(() => { buildUI(); if (document.getElementById("polytrackor-panel") || ++tries > 60) clearInterval(iv); }, 250);

  log("autoplayer v0.6 ready.");
})();
