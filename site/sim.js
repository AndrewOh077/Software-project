// "Break it yourself": a small model of ResiliGuard that runs in the visitor's browser.
// The numbers below are the team's real settings (controller/config.py, ai/anomaly.py); the traffic
// and server behaviour are simplified. Recorded runs of the real code are in replay.js.
(() => {
  const root = document.getElementById("sim");
  if (!root) return;
  const $ = (s) => root.querySelector(s);
  const NAMES = ["app1", "app2", "app3"];
  const RULES = {
    probeEvery: 1, failThreshold: 3, bootTime: 4, // controller: check every 1 s, 3 misses = down
    ramp: [10, 25, 50, 100], rampStep: 3, // traffic back in steps, 3 s apart
    maxRestarts: 3, restartWindow: 120, // more restarts than this in 120 s = quarantined
    warnWeight: 50, warnFor: 30, // AI warning: half the traffic for 30 s
    aiWindow: 5, aiInARow: 2, // AI looks at 5 s windows, alerts after 2 bad ones in a row
  };
  const RPS = 100, DT = 0.1;
  const WORD = { HEALTHY: "healthy", SUSPECT: "suspect", DOWN: "down", RESTARTING: "restarting", WARMING: "warming up", QUARANTINED: "quarantined", WARNED: "warned by AI", BROKEN: "broken" };
  let s;

  function reset() {
    s = {
      t: 0, acc: 0, total: 0, failed: 0, history: [], log: [],
      servers: NAMES.map((name) => ({
        name, fault: "none", up: true, state: "HEALTHY", weight: 100, misses: 0, sinceProbe: 0,
        timer: 0, rampAt: 0, restarts: [], warnUntil: 0, lastWarn: -99, bad: 0,
        win: { req: 0, fail: 0, lat: [] }, sec: { req: 0, fail: 0, lat: [] }, shown: { share: 0, err: 0, p95: 0 },
      })),
      bucket: { req: 0, fail: 0 },
    };
    note("sim", "All three servers are healthy. Break one.");
    render();
  }

  const mode = () => root.querySelector('input[name="simmode"]:checked').value; // none | rules | ai
  const speed = () => Number(root.querySelector('input[name="simspeed"]:checked').value);
  const target = () => s.servers[NAMES.indexOf(root.querySelector('input[name="simtarget"]:checked').value)];
  function note(src, text) { s.log.push({ t: s.t, src, text }); }

  // ---- the user's buttons
  const FAULTS = {
    crash: (v) => { v.fault = "crash"; v.up = false; note("chaos", `${v.name} crashes`); },
    errors: (v) => { v.fault = "errors"; note("chaos", `${v.name} starts failing 30% of requests, but says it is fine`); },
    slow: (v) => { v.fault = "slow"; note("chaos", `${v.name} slows down, but says it is fine`); },
    fix: (v) => {
      v.fault = "none"; v.up = true; v.misses = 0; v.restarts = []; v.warnUntil = 0; v.bad = 0;
      if (v.state !== "HEALTHY") { v.state = "HEALTHY"; v.weight = 100; }
      note("chaos", `a person fixes ${v.name}`);
    },
  };

  // ---- one step of the model
  function step() {
    s.t += DT;
    const m = mode();
    // gateway: share traffic by weight (no protection: equal shares, no matter what)
    const live = s.servers.map((v) => (m === "none" ? 1 : v.weight));
    const sum = live.reduce((a, b) => a + b, 0);
    for (const [i, v] of s.servers.entries()) {
      const n = sum ? (RPS * DT * live[i]) / sum : 0;
      let fail = 0, lat = 0.09 + Math.random() * 0.03;
      if (!v.up || v.state === "RESTARTING") fail = n;
      else if (v.fault === "errors") fail = n * 0.3;
      else if (v.fault === "slow") { lat = 0.8 + Math.random() * 0.4; fail = n * 0.05; } // some time out
      for (const b of [v.win, v.sec]) { b.req += n; b.fail += fail; if (n) b.lat.push(lat); }
      s.bucket.req += n; s.bucket.fail += fail; s.total += n; s.failed += fail;
    }
    if (!sum) { s.bucket.fail += RPS * DT; s.bucket.req += RPS * DT; s.total += RPS * DT; s.failed += RPS * DT; }
    if (m !== "none") s.servers.forEach(controller);
    if (m === "ai") s.servers.forEach(ai);
  }

  function controller(v) {
    if (v.state === "QUARANTINED") return;
    if (v.state === "RESTARTING") {
      if ((v.timer -= DT) <= 0) { v.up = true; v.fault = "none"; v.state = "WARMING"; v.rampAt = 0; v.weight = RULES.ramp[0]; v.timer = RULES.rampStep; note("controller", `${v.name} is back up, gets ${v.weight}% of its traffic`); }
      return;
    }
    if (v.state === "WARMING") {
      if ((v.timer -= DT) <= 0) {
        v.weight = RULES.ramp[++v.rampAt]; v.timer = RULES.rampStep;
        if (v.weight >= 100) { v.state = "HEALTHY"; note("controller", `${v.name} is fully back`); }
        else note("controller", `${v.name} gets ${v.weight}% of its traffic`);
      }
      return;
    }
    if ((v.sinceProbe += DT) < RULES.probeEvery) return;
    v.sinceProbe = 0;
    if (v.up) { if (v.misses) { v.misses = 0; } return; } // a quiet failure still answers the health check
    v.misses += 1;
    if (v.misses === 1) { v.state = "SUSPECT"; v.weight = 0; note("controller", `${v.name} missed a health check, traffic moved away`); }
    if (v.misses < RULES.failThreshold) return;
    v.restarts = v.restarts.filter((t) => s.t - t < RULES.restartWindow);
    if (v.restarts.length >= RULES.maxRestarts) { v.state = "QUARANTINED"; note("controller", `${v.name} keeps crashing: quarantined, a person must look`); return; }
    v.restarts.push(s.t); v.state = "RESTARTING"; v.timer = RULES.bootTime; v.misses = 0;
    note("controller", `${v.name} is down, restarting it`);
  }

  function ai(v) {
    if (s.t - (v.winStart || 0) < RULES.aiWindow) return;
    v.winStart = s.t;
    const w = v.win; v.win = { req: 0, fail: 0, lat: [] };
    if (w.req < 1 || !v.up || v.state !== "HEALTHY") { v.bad = 0; return; }
    const sick = w.fail / w.req > 0.05 || p95(w.lat) > 0.3;
    v.bad = sick ? v.bad + 1 : 0;
    if (v.bad >= RULES.aiInARow && s.t - v.lastWarn >= RULES.warnFor) {
      v.lastWarn = s.t; v.warnUntil = s.t + RULES.warnFor; v.weight = RULES.warnWeight;
      note("ai", `${v.name} still says it is fine, but its numbers look wrong: warning the controller`);
      note("controller", `${v.name} gets ${RULES.warnWeight}% of its traffic for ${RULES.warnFor} s`);
    }
    if (v.warnUntil && s.t >= v.warnUntil && !sick) { v.warnUntil = 0; v.weight = 100; note("controller", `${v.name} looks fine again, full traffic`); }
  }

  const p95 = (xs) => { if (!xs.length) return 0; const a = [...xs].sort((x, y) => x - y); return a[Math.floor(a.length * 0.95)] || a[a.length - 1]; };

  // ---- drawing
  const pct = (x) => `${(x * 100).toFixed(1)}%`;
  const esc = (t) => t.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  function everySecond() {
    s.history.push(s.bucket.req ? s.bucket.fail / s.bucket.req : 0);
    if (s.history.length > 60) s.history.shift();
    s.bucket = { req: 0, fail: 0 };
    const total = s.servers.reduce((a, v) => a + v.sec.req, 0);
    for (const v of s.servers) {
      v.shown = { share: total ? v.sec.req / total : 0, err: v.sec.req ? v.sec.fail / v.sec.req : null, p95: p95(v.sec.lat) };
      v.sec = { req: 0, fail: 0, lat: [] };
    }
  }
  function render() {
    const m = mode();
    for (const v of s.servers) {
      const el = root.querySelector(`#sim-${v.name}`);
      let st = v.state;
      if (m === "none" && v.fault !== "none") st = v.up ? "BROKEN" : "DOWN";
      if (v.warnUntil && st === "HEALTHY") st = "WARNED";
      const tag = el.querySelector(".state");
      tag.dataset.s = st === "WARNED" || st === "BROKEN" ? "SUSPECT" : st;
      tag.textContent = WORD[st];
      el.querySelector(".rps").textContent = `${Math.round(v.shown.share * 100)}%`;
      el.querySelector(".share i").style.setProperty("--w", `${(v.shown.share * 100).toFixed(1)}%`);
      el.querySelector(".err").textContent = v.shown.err === null ? "none" : `${Math.round(v.shown.err * 100)}%`;
      el.querySelector(".p95").textContent = v.shown.p95 ? `${Math.round(v.shown.p95 * 1000)} ms` : "-";
      if (v.shown.err >= 0.05) el.dataset.sick = ""; else delete el.dataset.sick;
    }
    const last5 = s.history.slice(-5);
    $("#sim-now").textContent = pct(last5.length ? last5.reduce((a, b) => a + b, 0) / last5.length : 0);
    $("#sim-total").textContent = `${Math.round(s.total).toLocaleString("en")} requests, ${pct(s.total ? s.failed / s.total : 0)} failed`;
    $("#sim-clock").textContent = `${Math.floor(s.t)} s`;
    const pts = s.history.map((y, i) => `${i + 60 - s.history.length},${(100 - Math.min(y, 1) * 100).toFixed(1)}`).join(" ");
    $("#sim-line").setAttribute("points", pts || "0,100");
    $("#sim-feed").innerHTML = s.log.slice(-6).reverse()
      .map((e) => `<li data-src="${e.src}"><b>${Math.floor(e.t)} s</b><span>${esc(e.text)}</span></li>`).join("");
  }

  // ---- clock: runs only while the section is on screen
  let on = false, last = 0, carry = 0;
  function tick(ts) {
    if (!on) return;
    carry += Math.min(0.5, (ts - last) / 1000) * speed();
    last = ts;
    while (carry >= DT) {
      carry -= DT;
      const before = Math.floor(s.t);
      step();
      if (Math.floor(s.t) > before) everySecond();
    }
    render();
    requestAnimationFrame(tick);
  }
  new IntersectionObserver(([e]) => {
    const was = on; on = e.isIntersecting;
    if (on && !was) { last = performance.now(); requestAnimationFrame(tick); }
  }).observe(root);

  for (const b of root.querySelectorAll("[data-fault]")) b.addEventListener("click", () => { FAULTS[b.dataset.fault](target()); render(); });
  $("#sim-reset").addEventListener("click", reset);
  for (const r of root.querySelectorAll('input[name="simmode"]')) r.addEventListener("change", () => {
    note("sim", { none: "Protection off: traffic is split evenly, nobody repairs anything", rules: "Controller on: checks every server every second", ai: "Controller and AI on" }[mode()]);
    if (mode() === "none") for (const v of s.servers) { v.weight = 100; v.warnUntil = 0; if (v.state !== "HEALTHY" && v.up) v.state = "HEALTHY"; }
    render();
  });
  root.classList.add("js");
  reset();
})();
