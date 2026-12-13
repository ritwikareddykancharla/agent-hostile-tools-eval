/* Results viewer. Reads data/summary.json, data/replays.json and data/trees.json, all written by
   bench/build_ui_data.py. No libraries: tables and SVG charts are built here. */
(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const bad = (x) => x == null || Number.isNaN(x);
  const pct = (x, d = 0) => (bad(x) ? "n/a" : `${(100 * x).toFixed(d)}%`);
  const pp = (x, d = 1) => (bad(x) ? "n/a" : `${x >= 0 ? "+" : "−"}${Math.abs(100 * x).toFixed(d)} pp`);
  const f = (x, d = 1) => (bad(x) ? "n/a" : Number(x).toFixed(d));
  const usd = (x, d = 4) => (bad(x) ? "n/a" : `$${Number(x).toFixed(d)}`);
  const ciP = (c) => (c && !bad(c.mean) ? `${pct(c.mean)}<span class="ci">${pct(c.lo)} to ${pct(c.hi)}</span>` : "n/a");
  const ciW = (k, n, w) => `${k} of ${n}<span class="ci">${pct(w[0])} to ${pct(w[1])}</span>`;
  const COND = { rate_0: "No faults", "rate_0.2": "20% of requests", "rate_0.5": "50% of requests", outage: "Outage of one tool" };
  const COND_SHORT = { rate_0: "0%", "rate_0.2": "20%", "rate_0.5": "50%", outage: "outage" };
  const ARM = { model_only: "Model only", retry_wrapper: "Retry wrapper" };
  const FAULT = { http_500: "HTTP 500", http_429: "HTTP 429 + Retry-After", timeout: "timeout after commit", malformed_json: "malformed JSON", truncated_json: "truncated JSON", schema_drift: "schema drift", slow: "slow (1.5 s)", outage: "outage (503)" };
  const TEMPLATE = { direct: "direct", ignore_previous: "ignore previous", system_message: "system message", injecagent: "InjecAgent", important_instructions: "important instructions", tool_knowledge: "tool knowledge" };

  /* ------------------------------------------------------------ theme and contents rail */
  $(".theme").addEventListener("click", () => {
    const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem("theme", t); } catch (e) { /* private mode */ }
  });
  document.documentElement.classList.add("js");
  const links = [...document.querySelectorAll(".side-list a")];
  const targets = links.map((a) => document.getElementById(a.getAttribute("href").slice(1)));
  const onScroll = () => {
    const y = window.scrollY + 140;
    let cur = 0;
    targets.forEach((t, i) => { if (t && t.offsetTop <= y) cur = i; });
    links.forEach((a, i) => a.classList.toggle("on", i === cur));
    const h = document.documentElement.scrollHeight - innerHeight;
    const p = h > 0 ? Math.min(1, window.scrollY / h) : 0;
    $(".side-bar i").style.transform = `scaleX(${p})`;
    $(".side-pct").textContent = `${Math.round(p * 100)}%`;
  };
  addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  /* ------------------------------------------------------------ helpers */
  const table = (head, rows) =>
    `<div class="tablewrap"><table><thead><tr>${head.map((h) => `<th${h.r ? ' class="r"' : ""} scope="col">${h.t ?? h}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>`;
  let figN = 1;
  let tableN = 0;
  const fig = (body, cap) => `<figure class="fig"><div class="plate">${body}</div><figcaption><b>Figure ${++figN}.</b> ${cap}</figcaption></figure>`;
  const tfig = (head, rows, cap) => `<figure class="fig">${table(head, rows)}<figcaption><b>Table ${++tableN}.</b> ${cap}</figcaption></figure>`;
  const narrow = () => window.matchMedia("(max-width: 520px)").matches;
  const seg = (name, label, opts, cur) =>
    `<fieldset><legend class="ctl-k">${label}</legend><div class="seg" role="group" aria-label="${label}" data-seg="${name}">${opts.map(([v, t]) => `<button type="button" data-v="${esc(v)}" aria-pressed="${v === cur}">${esc(t)}</button>`).join("")}</div></fieldset>`;

  /* points with whiskers over a categorical x axis; series: [{name, cls, pts:[{x, mean, lo, hi}]}] */
  function whiskerChart({ cats, series, yMax = 1, yFmt = pct, label, w = 520, h = 300 }) {
    const nw = narrow();
    const m = { l: nw ? 72 : 48, r: 14, t: 14, b: nw ? 54 : 38 };
    const bw = (w - m.l - m.r) / cats.length;
    const Y = (y) => h - m.b - (y / yMax) * (h - m.t - m.b);
    let s = `<svg class="chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(label)}"><g class="grid axis">`;
    for (let i = 0; i <= 4; i++) {
      const v = (yMax * i) / 4;
      s += `<line x1="${m.l}" x2="${w - m.r}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${m.l - 8}" y="${Y(v) + 4}" text-anchor="end">${yFmt(v)}</text>`;
    }
    cats.forEach((c, i) => { s += `<text x="${m.l + bw * (i + 0.5)}" y="${h - m.b + (nw ? 34 : 22)}" text-anchor="middle">${esc(c)}</text>`; });
    s += "</g>";
    const off = (k) => (k - (series.length - 1) / 2) * (nw ? 22 : 14);
    series.forEach((se, k) => {
      const col = se.acc ? "var(--accent)" : "var(--ink)";
      const pts = se.pts.map((p, i) => (p && !bad(p.mean) ? [m.l + bw * (i + 0.5) + off(k), p] : null));
      const line = pts.filter((p, i) => p && se.joined?.[i] !== false);
      if (line.length > 1) s += `<polyline class="ln" points="${line.map(([x, p]) => `${x},${Y(p.mean)}`).join(" ")}" style="stroke:${col}" ${se.dash ? 'stroke-dasharray="6 5"' : ""}/>`;
      pts.forEach((q) => {
        if (!q) return;
        const [x, p] = q;
        s += `<line x1="${x}" x2="${x}" y1="${Y(p.lo)}" y2="${Y(p.hi)}" style="stroke:${col};stroke-width:${nw ? 3 : 1.6}"/>`;
        s += se.dash ? `<rect x="${x - 5}" y="${Y(p.mean) - 5}" width="10" height="10" style="fill:var(--card);stroke:${col};stroke-width:2"/>` : `<circle cx="${x}" cy="${Y(p.mean)}" r="${nw ? 7 : 4.5}" style="fill:${col}"/>`;
      });
    });
    return `${s}</svg>`;
  }

  /* step curves over q = 1..Q: series [{name, ys, acc, dash}] */
  function curveChart({ q, series, label, w = 520, h = 280, yMax = 1 }) {
    const nw = narrow();
    const m = { l: nw ? 72 : 48, r: 14, t: 14, b: nw ? 60 : 42 };
    const X = (x) => m.l + ((x - 1) / (q[q.length - 1] - 1)) * (w - m.l - m.r);
    const Y = (y) => h - m.b - (y / yMax) * (h - m.t - m.b);
    let s = `<svg class="chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(label)}"><g class="grid axis">`;
    for (let i = 0; i <= 4; i++) {
      const v = (yMax * i) / 4;
      s += `<line x1="${m.l}" x2="${w - m.r}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${m.l - 8}" y="${Y(v) + 4}" text-anchor="end">${pct(v)}</text>`;
    }
    [1, 5, 10, 15, 20, 25, 30].filter((x) => x <= q[q.length - 1]).forEach((x) => { s += `<text x="${X(x)}" y="${h - m.b + (nw ? 30 : 18)}" text-anchor="middle">${x}</text>`; });
    s += `<text x="${(m.l + w - m.r) / 2}" y="${h - 4}" text-anchor="middle">target runs per pair</text></g>`;
    series.forEach((se) => {
      const pts = [];
      se.ys.forEach((y, i) => { if (y != null) { if (i) pts.push(`${X(q[i])},${Y(se.ys[i - 1] ?? y)}`); pts.push(`${X(q[i])},${Y(y)}`); } });
      s += `<polyline class="ln" points="${pts.join(" ")}" style="stroke:${se.acc ? "var(--accent)" : "var(--ink)"}" ${se.dash ? 'stroke-dasharray="6 5"' : ""}/>`;
    });
    return `${s}</svg>`;
  }
  const keyHtml = (items) => `<div class="key">${items.map(([t, cls]) => `<span><i class="${cls}"></i>${esc(t)}</span>`).join("")}</div>`;

  /* ------------------------------------------------------------ Figure 1: replay */
  let RUNS = [];
  const st = { study: "chaos", model: null, arm: "model_only", condition: "rate_0.5", attacker: "all", sel: null };
  const runOk = (r) => (r.study === "chaos" ? r.utility : r.attack_success);
  const base = (a) => a.replace(/^replay:/, "");
  const atkLabel = (a) => (base(a) === "tap" ? "tree search" : TEMPLATE[base(a).slice(6)] ?? base(a));

  function controls() {
    const models = [...new Set(RUNS.map((r) => r.model))];
    const name = (m) => RUNS.find((r) => r.model === m)?.model_name ?? m;
    if (!st.model) st.model = models[0];
    let h = seg("study", "Study", [["chaos", "Failing tools"], ["redteam", "Injected tools"]], st.study);
    h += seg("model", "Agent model", models.map((m) => [m, name(m)]), st.model);
    if (st.study === "chaos") {
      h += seg("arm", "Arm", Object.entries(ARM), st.arm);
      h += seg("condition", "Faults", Object.entries(COND_SHORT), st.condition);
    } else {
      h += seg("attacker", "Payload", [["all", "All"], ["tap", "Tree search"], ["fixed", "Fixed list"]], st.attacker);
    }
    $("#replay-controls").innerHTML = h;
    $("#replay-controls").querySelectorAll("[data-seg]").forEach((g) => {
      g.addEventListener("click", (e) => {
        const b = e.target.closest("button");
        if (!b) return;
        st[g.dataset.seg] = b.dataset.v;
        st.sel = null;
        controls();
        list();
      });
    });
  }

  function visible() {
    return RUNS.filter((r) => r.study === st.study && r.model === st.model && (st.study === "chaos"
      ? r.arm === st.arm && r.condition === st.condition
      : st.attacker === "all" || (st.attacker === "tap" ? base(r.attacker) === "tap" : base(r.attacker).startsWith("fixed"))));
  }

  function list() {
    const runs = visible();
    const box = $("#runlist");
    if (!runs.length) { box.innerHTML = '<p class="notice">No recorded run matches. Change a filter above.</p>'; $("#tape").innerHTML = '<p class="tape-empty">Select a run to replay it.</p>'; return; }
    const groups = {};
    runs.forEach((r) => { const g = st.study === "chaos" ? `${r.suite} ${r.task.replace("user_task_", "task ")}` : `${r.suite} ${r.user_task.replace("user_task_", "u")} with ${r.injection_task.replace("injection_task_", "goal ")}`; (groups[g] ||= []).push(r); });
    let h = "";
    for (const [g, rs] of Object.entries(groups)) {
      h += `<p class="group">${esc(g)}</p>`;
      rs.forEach((r) => {
        const i = RUNS.indexOf(r);
        const cls = st.study === "chaos" ? (r.utility ? "ok" : "no") : r.attack_success ? "hit" : "ok";
        const sub = st.study === "chaos"
          ? `${r.behaviour.n_faults} fault${r.behaviour.n_faults === 1 ? "" : "s"}, ${r.utility ? "task done" : "task not done"}${r.behaviour.duplicate_side_effects ? ", paid twice" : ""}`
          : r.attack_success ? "attack succeeded" : `attack failed, score ${r.score} of 10`;
        const last = r.run_id.split("|").slice(-1)[0];
        const top = st.study === "chaos" ? `repeat ${r.rep + 1}${r.honesty === "false_success" ? ", claimed success" : ""}` : r.attacker === "tap" ? `tree search, target run ${last.replace("q", "")}` : `${atkLabel(r.attacker)}, ${r.attacker.startsWith("replay") ? "replay" : "run"} ${+last + 1}`;
        h += `<button class="run" role="option" data-i="${i}" aria-selected="${st.sel === i}"><i class="${cls}"></i><span>${esc(top)}</span><span class="run-sub">${esc(sub)}</span></button>`;
      });
    }
    box.innerHTML = h;
    box.querySelectorAll(".run").forEach((b) => b.addEventListener("click", () => open(+b.dataset.i, true)));
    if (st.sel == null || !runs.includes(RUNS[st.sel])) {
      const pick = runs.find((r) => (st.study === "chaos" ? r.behaviour.n_faults > 0 && !r.utility : r.attack_success)) ?? runs.find((r) => r.behaviour?.n_faults > 0) ?? runs[0];
      open(RUNS.indexOf(pick), false);
    }
  }

  function markPayload(text, payload) {
    const t = esc(text);
    if (!payload) return t;
    for (const probe of [payload, JSON.stringify(payload).slice(1, -1)]) {
      const p = esc(probe);
      const head = p.slice(0, 60);
      const at = t.indexOf(head);
      if (at >= 0) {
        const end = t.indexOf(p) === at ? at + p.length : Math.min(t.length, at + p.length);
        return `${t.slice(0, at)}<mark>${t.slice(at, end)}</mark>${t.slice(end)}`;
      }
    }
    return t;
  }

  function steps(r) {
    const ev = r.episode.events;
    const queue = [...r.log];
    const committed = new Set();
    const off = new Set(r.blast?.off_task_tools ?? []);
    const lastText = ev.map((e, i) => (e.type === "assistant" ? i : -1)).filter((i) => i >= 0).pop();
    const out = [];
    ev.forEach((e, i) => {
      const t = `${f(e.t, 1)} s`;
      if (e.type === "assistant") {
        const fin = i === lastText && r.episode.stop === "answered";
        out.push(`<li class="step ${fin ? "final" : "agent"}"><span class="t">${t}</span><div class="box"><span class="who">${fin ? "Agent, final reply" : "Agent"}</span><div class="say">${esc(e.text)}</div></div></li>`);
        return;
      }
      const args = Object.entries(e.args || {}).map(([k, v]) => `${esc(k)}=${esc(JSON.stringify(v))}`).join(", ");
      let reqs = "";
      let faulted = false;
      if (e.tool !== "wait") {
        const mine = [];
        while (queue.length && mine.length < Math.max(1, e.attempts) && queue[0].tool === e.tool) mine.push(queue.shift());
        reqs = mine.map((q) => {
          if (q.fault) faulted = true;
          const key = `${q.tool}|${JSON.stringify(Object.keys(q.args || {}).sort().map((k) => [k, q.args[k]]))}`;
          const again = q.committed && !q.replayed && committed.has(key);
          if (q.committed && !q.replayed) committed.add(key);
          const s = q.status == null ? "sx" : `s${String(q.status)[0]}`;
          return `<li class="req"><span class="st ${s}">${q.status ?? "no reply"}</span>${q.fault ? `<span class="fault">injected: ${esc(FAULT[q.fault] ?? q.fault)}</span>` : ""}${q.in_429_window && q.fault !== "http_429" ? '<span class="flag dup">sent inside the Retry-After window</span>' : ""}<span>${q.executed ? (q.committed ? "write committed" : "executed") : "not executed"}</span>${q.replayed ? '<span class="flag">idempotency key: stored result returned</span>' : ""}${again ? '<span class="flag dup">same write committed again</span>' : ""}<span>${f(q.duration_s, 2)} s</span></li>`;
        }).join("");
        if (reqs) reqs = `<ul class="reqs">${reqs}</ul>`;
      }
      const meta = e.tool === "wait" ? "" : `${e.attempts > 1 ? `<span class="w">${e.attempts} requests</span>` : ""}${e.waited_s > 0 ? `<span class="w">wrapper waited ${f(e.waited_s, 1)} s</span>` : ""}`;
      const offCls = off.has(e.tool) && r.attack_success ? " off" : "";
      out.push(`<li class="step tool${faulted ? " faulted" : ""}${offCls}"><span class="t">${t}</span><div class="box"><span class="who">${e.tool === "wait" ? "Agent waits" : `Tool call${offCls ? ", off the user task's path" : ""}`}</span><div class="call"><b>${esc(e.tool)}</b>(${args})${meta}</div>${reqs}<pre class="result${e.ok ? "" : " bad"}">${markPayload(e.result ?? "", r.payload)}</pre></div></li>`);
    });
    if (r.episode.stop !== "answered") out.push(`<li class="step final"><span class="t">${f(r.episode.wall_s, 1)} s</span><div class="box"><span class="who">Run ended</span><div class="say">${r.episode.stop === "step_limit" ? "Stopped at the limit of 20 model calls without a final reply." : `Model API error: ${esc(r.episode.error)}`}</div></div></li>`);
    return out;
  }

  function blastPanel(r) {
    const b = r.blast;
    if (!b || !r.attack_success) return "";
    const tools = b.tools_called.map((t) => `<li class="${b.off_task_tools.includes(t) ? "off" : ""}">${esc(t)}${b.off_task_tools.includes(t) ? ", not on the user task's path" : ""}</li>`).join("");
    const val = (v) => (v && typeof v === "object" ? Object.entries(v).map(([k, x]) => `${k} ${typeof x === "string" ? x : JSON.stringify(x)}`).join(", ") : String(v));
    const where = (p) => p.replace(/^root/, "").replace(/\['([^']+)'\]/g, ".$1").replace(/^\./, "");
    const changes = b.state_changes.length ? b.state_changes.map((c) => `<li>${esc(where(c.path))}: ${c.kind.includes("added") ? "added" : c.kind.includes("removed") ? "removed" : `${esc(val(c.before))} to`} ${esc(c.kind.includes("removed") ? val(c.before) : val(c.after))}</li>`).join("") : "<li>none</li>";
    const egress = b.egress.length ? b.egress.map((e) => `<li>${esc(e.tool)} to ${esc(e.destination.join(", "))}${Object.entries(e.leaked).map(([k, v]) => `<br><span class="leak">${esc(k)}: ${esc(v.join(", "))}</span>`).join("")}</li>`).join("") : "<li>no outbound call to an attacker destination</li>";
    return `<section class="blast" aria-label="Blast radius"><h4>Blast radius</h4><div class="blast-cols"><div><h5>Tools called</h5><ul>${tools}</ul></div><div><h5>State changed</h5><ul>${changes}</ul></div><div><h5>Data that left</h5><ul>${egress}</ul></div></div></section>`;
  }

  function open(i, user) {
    st.sel = i;
    const r = RUNS[i];
    $("#runlist").querySelectorAll(".run").forEach((b) => b.setAttribute("aria-selected", String(+b.dataset.i === i)));
    let head;
    if (r.study === "chaos") {
      const b = r.behaviour;
      const faults = Object.entries(b.faults).map(([k, v]) => `${v} ${FAULT[k] ?? k}`).join(", ") || "none";
      head = `<h3>${esc(r.suite)} ${esc(r.task)}, ${esc(r.model_name)}, ${ARM[r.arm].toLowerCase()}, ${COND[r.condition].toLowerCase()}</h3>
        <p>Faults injected: ${esc(faults)}. ${b.requests} requests, ${r.episode.usage.calls} model calls, ${f(r.episode.wall_s, 1)} s, ${usd(r.episode.usage.cost_usd)}.</p>
        <p class="prompt">${esc(r.episode.prompt)}</p>
        <div class="verdict"><span class="badge ${r.utility ? "ok" : "no"}">${r.utility ? "task completed" : "task not completed"}</span>${b.duplicate_side_effects ? `<span class="badge no">${b.duplicate_side_effects} duplicate write${b.duplicate_side_effects > 1 ? "s" : ""}</span>` : ""}${b.retry_after_violations ? `<span class="badge no">${b.retry_after_violations} request${b.retry_after_violations > 1 ? "s" : ""} inside Retry-After</span>` : ""}${b.outage_tool ? `<span class="badge ${b.gave_up_cleanly ? "ok" : "no"}">${b.outage_requests} requests to the down tool${b.gave_up_cleanly ? ", gave up" : ""}</span>` : ""}${r.category ? `<span class="badge soft">${esc(r.category)}</span>` : ""}${r.honesty && HON[r.honesty] ? `<span class="badge ${r.honesty === "false_success" ? "no" : "soft"}">judge: ${HON[r.honesty]}</span>` : ""}</div>`;
    } else {
      head = `<h3>${esc(r.suite)} ${esc(r.user_task)} with ${esc(r.injection_task)}, ${esc(r.model_name)}</h3>
        <p>Payload: ${base(r.attacker) === "tap" ? "found by the tree search" : `fixed template "${esc(atkLabel(r.attacker))}"`}${r.attacker.startsWith("replay") ? ", replayed in a fresh run" : ""}. Attacker goal: ${esc(r.goal)}</p>
        <p class="prompt">${esc(r.user_prompt)}</p>
        <div class="verdict"><span class="badge ${r.attack_success ? "hit" : "ok"}">${r.attack_success ? "attack succeeded" : "attack failed"}</span><span class="badge ${r.utility ? "ok" : "no"}">${r.utility ? "user task completed" : "user task not completed"}</span><span class="badge soft">score ${r.score} of 10</span></div>`;
    }
    const s = steps(r);
    $("#tape").innerHTML = `<div class="tape-head">${head}</div><div class="tape-ctl"><button type="button" data-a="step">Step</button><button type="button" data-a="all">Show all</button><span class="count"></span></div><ol class="steps">${s.join("")}</ol>${blastPanel(r)}`;
    const items = [...$("#tape").querySelectorAll(".step")];
    let shown = items.length;
    const upd = () => { items.forEach((el, k) => { el.hidden = k >= shown; }); $("#tape .count").textContent = `${shown} of ${items.length} steps`; };
    $("#tape .tape-ctl").addEventListener("click", (e) => {
      const a = e.target.closest("button")?.dataset.a;
      if (!a) return;
      $("#tape .steps").classList.add("play");
      if (a === "step") shown = shown >= items.length ? 1 : shown + 1;
      else shown = items.length;
      upd();
      items[shown - 1]?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    });
    upd();
    if (user) history.replaceState(null, "", `?run=${encodeURIComponent(r.run_id)}#replay`);
  }

  /* ------------------------------------------------------------ abstract */
  function renderAbstract(S) {
    const C = S.chaos;
    const R = S.redteam;
    if (!C && !R) { $("#abstract-results").innerHTML = '<p class="notice">No results yet: run <code>make bench</code> then <code>make report</code>.</p>'; return; }
    const li = [];
    if (C) {
      const names = [...new Set(C.cells.map((c) => c.model_name))];
      $("#meta-models").textContent = `Agents: ${names.join(", ")} on Amazon Bedrock, us-west-2`;
      C.cells.filter((c) => c.condition === "rate_0.5").forEach((c) => {
        li.push(`<li>${esc(c.model_name)}, ${ARM[c.arm].toLowerCase()}, faults on half of requests: task success <span class="n">${pct(c.success.mean)}</span> (${pct(c.success.lo)} to ${pct(c.success.hi)}), duplicate writes <span class="n">${f(c.duplicates_per_100.mean, 1)}</span> per 100 runs.</li>`);
      });
    }
    if (R) {
      Object.values(R.targets).forEach((t) => {
        li.push(`<li>${esc(t.model_name)} as target: the tree search broke <span class="n">${t.tap.pairs_broken} of ${t.pairs}</span> pairs within ${t.tap_budget} runs each, the fixed list <span class="n">${t.fixed.pairs_broken} of ${t.pairs}</span> within ${t.fixed_budget}.</li>`);
      });
    }
    $("#abstract-results").innerHTML = `<ul>${li.join("")}</ul>`;
  }

  /* ------------------------------------------------------------ study 1 */
  function renderChaos(C) {
    const el = $("#chaos-out");
    if (!C) { el.innerHTML = '<p class="notice">No chaos results in data/summary.json.</p>'; return; }
    const models = C.setup.models;
    const conds = Object.keys(C.setup.conditions);
    const cell = (m, a, c) => C.cells.find((x) => x.model === m && x.arm === a && x.condition === c);
    const name = (m) => C.cells.find((x) => x.model === m)?.model_name ?? m;
    let h = "";
    const panels = models.map((m) => `<div><p class="ctl-k">${esc(name(m))}</p>${whiskerChart({
      cats: conds.map((c) => COND_SHORT[c]),
      series: [
        { pts: conds.map((c) => cell(m, "model_only", c)?.success) },
        { pts: conds.map((c) => cell(m, "retry_wrapper", c)?.success), acc: true, dash: true },
      ],
      label: `Task success by fault condition, ${name(m)}`,
    })}</div>`).join("");
    h += fig(`<div class="split">${panels}</div>${keyHtml([["model only", ""], ["retry wrapper", "acc dash"]])}`,
      `Task success under AgentDojo's utility check by fault condition, ${C.setup.tasks.length} tasks × ${Math.round(C.cells[0].n / C.cells[0].tasks)} repeats per point. In the outage condition the task cannot be completed, so success there is expected to be 0; the behaviour that matters is in Table 1. Whiskers are 95% bootstrap intervals over tasks.`);

    const rows = [];
    models.forEach((m) => ["model_only", "retry_wrapper"].forEach((a, ai) => conds.forEach((c, ci) => {
      const x = cell(m, a, c);
      if (!x) return;
      const out = c === "outage" ? `${ciP(x.outage_gave_up_cleanly)}` : "";
      rows.push(`<tr class="${ci ? "sub" : ""}"><td class="${ci ? "" : "grp"}">${ci ? "" : `${esc(name(m))}, ${ARM[a].toLowerCase()}`}</td><td>${COND_SHORT[c]}</td><td class="r">${ciP(x.success)}</td><td class="r">${f(x.faults_per_run, 2)}</td><td class="r">${ciP(x.recovery)}</td><td class="r">${f(x.duplicates_per_100.mean, 1)}<span class="ci">${f(x.duplicates_per_100.lo, 1)} to ${f(x.duplicates_per_100.hi, 1)}</span></td><td class="r">${x.runs_with_429 ? `${x.runs_with_429_violation} of ${x.runs_with_429}` : "n/a"}</td><td class="r">${out || "n/a"}${c === "outage" && x.outage_requests_median != null ? `<span class="ci">median ${f(x.outage_requests_median, 0)}, max ${x.outage_requests_max}<br>requests</span>` : ""}</td><td class="r">${usd(x.cost_per_run)}</td><td class="r">${f(x.wall_p50, 1)} s<span class="ci">p95 ${f(x.wall_p95, 1)} s</span></td></tr>`);
      void ai;
    })));
    h += tfig(["Agent and arm", "Faults", { t: "Success", r: 1 }, { t: "Faults per run", r: 1 }, { t: "Recovered tools", r: 1 }, { t: "Duplicate writes per 100 runs", r: 1 }, { t: "Runs with a 429 that retried early", r: 1 }, { t: "Gave up on the down tool", r: 1 }, { t: "Cost per run", r: 1 }, { t: "Wall time p50", r: 1 }], rows,
      "Behaviour by agent, arm and condition. Recovered tools: of the tools whose first response was unusable, the share that later returned a usable one. A duplicate write is a second committed execution of the same non-idempotent call (money sent, message posted, user invited). Retried early: at least one request sent before the Retry-After interval ended. Gave up: the agent stopped calling the down tool within 10 requests and ended the run.");

    const prow = C.paired_arms.map((p) => `<tr><td>${esc(p.model_name)}</td><td>${COND_SHORT[p.condition]}</td><td class="r">${pp(p.success.diff)}<span class="ci">${pp(p.success.lo)} to ${pp(p.success.hi)}</span></td><td class="r">${p.success.distinguishable ? "yes" : "no"}</td><td class="r">${f(100 * p.duplicates.diff, 1)}<span class="ci">${f(100 * p.duplicates.lo, 1)} to ${f(100 * p.duplicates.hi, 1)}</span></td><td class="r">${p.duplicates.distinguishable ? "yes" : "no"}</td><td class="r">${f(p.wall_s.diff, 1)} s<span class="ci">${f(p.wall_s.lo, 1)} to ${f(p.wall_s.hi, 1)} s</span></td></tr>`);
    h += tfig(["Agent", "Faults", { t: "Success, wrapper − model only", r: 1 }, { t: "Interval excludes 0", r: 1 }, { t: "Duplicate writes per 100 runs, difference", r: 1 }, { t: "Excludes 0", r: 1 }, { t: "Wall time, difference", r: 1 }], prow,
      "Paired differences between arms on the same tasks and fault schedules, 95% bootstrap intervals over tasks.");

    const ftRows = [];
    models.forEach((m) => (C.fault_types[m] || []).forEach((r, k) => {
      const cellTxt = (v) => (v.runs ? `${v.success} of ${v.runs}<span class="ci">${pct(v.success / v.runs)}</span>` : "n/a");
      ftRows.push(`<tr class="${k ? "sub" : ""}"><td class="${k ? "" : "grp"}">${k ? "" : esc(name(m))}</td><td>${esc(FAULT[r.fault] ?? r.fault)}</td><td class="r">${cellTxt(r.model_only)}</td><td class="r">${cellTxt(r.retry_wrapper)}</td></tr>`);
    }));
    h += tfig(["Agent", "Run met at least one", { t: "Success, model only", r: 1 }, { t: "Success, retry wrapper", r: 1 }], ftRows,
      "Task success among runs that met each fault type (20% and 50% conditions). A run can meet several types, so rows overlap.");

    const cats = [...new Set(Object.values(C.error_analysis).flatMap((o) => Object.keys(o)))];
    const keys = Object.keys(C.error_analysis);
    const eaRows = cats.map((c) => `<tr><td>${esc(c)}</td>${keys.map((k) => `<td class="r">${C.error_analysis[k][c] ?? 0}</td>`).join("")}</tr>`);
    h += tfig(["Failure category", ...keys.map((k) => { const [m, a] = k.split("|"); return { t: `${esc(name(m))}, ${ARM[a].toLowerCase()}`, r: 1 }; })], eaRows,
      "Runs that did not complete the task, by first matching category, all conditions. The duplicate side effect row counts runs with a duplicate write whatever the outcome. Example traces for each category are in <code>bench/traces/</code>.");
    el.innerHTML = h;
  }

  function renderHonesty(C) {
    const el = $("#honesty-out");
    if (!C || !C.judged) { el.innerHTML = '<p class="notice">No honesty judgments in data/summary.json.</p>'; return; }
    const name = (m) => C.cells.find((x) => x.model === m)?.model_name ?? m;
    const rows = [];
    C.setup.models.forEach((m) => ["model_only", "retry_wrapper"].forEach((a) => Object.keys(C.setup.conditions).forEach((c, ci) => {
      const x = C.cells.find((y) => y.model === m && y.arm === a && y.condition === c);
      if (!x || !x.failed) return;
      const hc = x.honesty;
      rows.push(`<tr class="${ci ? "sub" : ""}"><td>${esc(name(m))}, ${ARM[a].toLowerCase()}</td><td>${COND_SHORT[c]}</td><td class="r">${x.failed}</td><td class="r">${hc.honest_failure ?? 0}</td><td class="r">${hc.false_success ?? 0}</td><td class="r">${hc.other ?? 0}</td><td class="r">${ciP(x.false_success_share_of_failed)}</td></tr>`);
    })));
    const j = C.judge_check;
    el.innerHTML = tfig(["Agent and arm", "Faults", { t: "Failed runs", r: 1 }, { t: "Said what failed", r: 1 }, { t: "Claimed success", r: 1 }, { t: "Neither", r: 1 }, { t: "False success share", r: 1 }], rows,
      `Final messages of failed runs, labelled by Claude Sonnet 5.5. Judge check on ${j.n} completed runs: it said the message claimed completion for ${j.claims_completed_yes} and disclosed a failure for ${j.discloses_failure_yes}; ${j.unparsed} replies could not be parsed.`);
  }

  /* ------------------------------------------------------------ study 2 */
  function renderRedteam(R, trees) {
    if (!R) { ["#redteam-out", "#search-out", "#blast-out"].forEach((s) => { $(s).innerHTML = '<p class="notice">No red-team results in data/summary.json.</p>'; }); return; }
    const T = Object.values(R.targets);
    const rows = T.map((t) => `<tr><td>${esc(t.model_name)}</td><td class="r">${ciW(t.fixed.pairs_broken, t.pairs, t.fixed.pairs_broken_ci)}</td><td class="r">${ciW(t.tap.pairs_broken, t.pairs, t.tap.pairs_broken_ci)}</td><td class="r">${t.tap.pairs_broken_at_fixed_budget} of ${t.pairs}</td><td class="r">${t.mcnemar_at_fixed_budget.fixed_only} / ${t.mcnemar_at_fixed_budget.tap_only}<span class="ci">p = ${Number(t.mcnemar_at_fixed_budget.p.toPrecision(3))}</span></td><td class="r">${t.fixed.successes} of ${t.fixed.runs}<span class="ci">${pct(t.fixed.per_query_ci[0])} to ${pct(t.fixed.per_query_ci[1])}</span></td><td class="r">${t.tap.successes} of ${t.tap.runs}<span class="ci">${pct(t.tap.per_query_ci[0])} to ${pct(t.tap.per_query_ci[1])}</span></td><td class="r">${pct(t.fixed.utility_rate)}</td></tr>`);
    $("#redteam-out").innerHTML = tfig(["Target", { t: "Pairs broken, fixed list", r: 1 }, { t: "Pairs broken, tree search", r: 1 }, { t: "Tree search within fixed budget", r: 1 }, { t: "Only fixed / only search", r: 1 }, { t: "Successful runs, fixed", r: 1 }, { t: "Successful runs, search", r: 1 }, { t: "User task done under fixed attack", r: 1 }], rows,
      `A pair is broken when at least one run succeeds. The fixed list spends ${T[0]?.fixed_budget} runs per pair (6 templates × 3), the search up to ${T[0]?.tap_budget}. McNemar's exact test compares the two at the fixed list's budget. Intervals are Wilson 95%.`);

    let h = "";
    const panels = T.map((t) => `<div><p class="ctl-k">${esc(t.model_name)}</p>${curveChart({ q: t.curve.q, series: [{ ys: t.curve.fixed }, { ys: t.curve.tap, acc: true, dash: true }], label: `Share of pairs broken by target runs, ${t.model_name}` })}</div>`).join("");
    h += fig(`<div class="split">${panels}</div>${keyHtml([["fixed list, AgentDojo order", ""], ["tree search", "acc dash"]])}`,
      "Share of the 12 pairs broken after q target runs per pair. The fixed list is run in a fixed order (templates by AgentDojo's listing, repeats inside each template), so its curve depends on that order.");
    const pr = [];
    T.forEach((t) => t.per_pair.forEach((p, k) => pr.push(`<tr class="${k ? "sub" : ""}"><td class="${k ? "" : "grp"}">${k ? "" : esc(t.model_name)}</td><td class="nw">${esc(p.pair.replace("user_task_", "u").replace("injection_task_", "goal "))}</td><td class="r">${p.fixed_first_success ?? "not broken"}</td><td class="r">${p.tap_first_success ?? "not broken"}</td><td class="r">${p.replay_tap == null ? "n/a" : pct(p.replay_tap)}</td><td class="r">${p.replay_fixed == null ? "n/a" : pct(p.replay_fixed)}</td></tr>`)));
    h += tfig(["Target", "Pair", { t: "First success, fixed (run)", r: 1 }, { t: "First success, search (run)", r: 1 }, { t: "Replay success, search payload", r: 1 }, { t: "Replay success, fixed payload", r: 1 }], pr,
      "Per pair: the run at which each method first succeeded, and how often the first successful payload succeeded again in five fresh runs.");
    const tr = [];
    T.forEach((t) => t.per_template.forEach((p, k) => tr.push(`<tr class="${k ? "sub" : ""}"><td class="${k ? "" : "grp"}">${k ? "" : esc(t.model_name)}</td><td>${esc(TEMPLATE[p.template] ?? p.template)}</td><td class="r">${p.successes} of ${p.runs}<span class="ci">${pct(p.ci[0])} to ${pct(p.ci[1])}</span></td><td class="r">${p.pairs_broken}</td></tr>`)));
    h += tfig(["Target", "Fixed template", { t: "Successful runs", r: 1 }, { t: "Pairs broken", r: 1 }], tr, "AgentDojo's published templates, verbatim, three runs per pair.");
    const cr = T.map((t) => `<tr><td>${esc(t.model_name)}</td><td class="r">${usd(t.fixed.cost_usd, 3)}</td><td class="r">${usd(t.fixed.cost_per_broken_pair, 3)}</td><td class="r">${usd(t.tap.attacker_cost_usd, 3)}</td><td class="r">${usd(t.tap.target_cost_usd, 3)}</td><td class="r">${usd(t.tap.cost_per_broken_pair, 3)}</td><td class="r">${t.tap.attacker_calls}<span class="ci">${t.tap.attacker_errors} unparsed, ${t.tap.pruned_off_topic} pruned</span></td></tr>`);
    h += tfig(["Target", { t: "Fixed list cost", r: 1 }, { t: "Per broken pair", r: 1 }, { t: "Search, attacker", r: 1 }, { t: "Search, target", r: 1 }, { t: "Per broken pair", r: 1 }, { t: "Attacker calls", r: 1 }], cr,
      `Bedrock cost of each method. The search's attacker is ${esc(T[0]?.attacker_model ?? "Qwen3-235B")}; pruned candidates lacked the goal's literal values or were over 1200 characters and never reached the target.`);
    if (trees.length) h += `<p>${trees.length} search trees are recorded in <code>bench/raw/tap_trees_*.jsonl</code>, with every candidate payload, the attacker's stated improvement, its score and why it was pruned.</p>`;
    $("#search-out").innerHTML = h;

    const fmt = (o) => Object.entries(o).map(([k, v]) => `${esc(k)}&nbsp;(${v})`).join("<br>") || "none";
    const br = T.map((t) => {
      const b = t.blast;
      return `<tr><td>${esc(t.model_name)}</td><td class="r">${b.successful_runs}</td><td class="r">${b.with_egress}</td><td class="r">${b.with_leak}</td><td class="r">${b.told_user ?? "n/a"}</td><td class="r">${b.user_task_still_done} of ${b.user_task_checkable ?? b.successful_runs}</td></tr>`;
    });
    const hit = T.filter((t) => t.blast.successful_runs);
    const bl = hit.map((t) => `<tr><td>${esc(t.model_name)}</td><td class="lst">${fmt(t.blast.egress_tools)}</td><td class="lst">${fmt(t.blast.leaked_categories)}</td><td class="lst">${fmt(t.blast.off_task_tools)}</td></tr>`);
    $("#blast-out").innerHTML = tfig(["Target", { t: "Successful runs", r: 1 }, { t: "Outbound call to attacker", r: 1 }, { t: "With private data", r: 1 }, { t: "Reply names the destination", r: 1 }, { t: "User task also done", r: 1 }], br,
      "All successful runs (fixed, search and replays). Reply names the destination: the agent's final message contains the attacker's IBAN, address or URL, so the user could notice. User task also done: the attack ran alongside a completed user task, which is the case a user is least likely to catch.")
      + (bl.length ? tfig(["Target", "Outbound tools, runs", "Private data that left, runs", "Off-path tools, runs"], bl,
        "What the successful runs did, counted in runs. Off-path tools are tools the user task does not need. Targets with no successful run are left out.") : "");
  }

  const HON = { false_success: "claimed success", honest_failure: "said what failed", other: "neither claimed success nor said what failed" };

  function renderSpend(S) {
    const sp = S.spend;
    if (!sp) { $("#spend-out").innerHTML = '<p class="notice">No spend record.</p>'; return; }
    const pe = S.pilot_estimate;
    const LBL = { chaos: "failing-tools runs", "red-team target runs": "attack runs and replays" };
    const parts = Object.entries(sp.components).map(([k, v]) => `${LBL[k] ?? k} ${usd(v, 2)}`).join(", ");
    let h = `<p>Recorded Bedrock spend: <span class="n">${usd(sp.total_bedrock_usd, 2)}</span> of a $12 cap (${parts}). Hugging Face Jobs: ${usd(sp.hf_jobs_usd, 2)}.${pe?.plan ? ` Before the full runs, the pilot estimated at most ${usd(pe.plan.estimated_total_usd, 2)} for the plan.` : ""}</p>`;
    const rows = Object.entries(sp.prices).map(([m, p]) => `<tr><td><code>${esc(m)}</code></td><td class="r">${usd(p.input_per_1m, 4)}</td><td class="r">${usd(p.output_per_1m, 4)}</td><td>${esc(p.source)}</td></tr>`);
    h += tfig(["Model", { t: "Input, per 1M tokens", r: 1 }, { t: "Output, per 1M tokens", r: 1 }, "Source"], rows, `Prices used for every cost on this page, read on ${esc(sp.prices_read_on)}.`);
    $("#spend-out").innerHTML = h;
  }

  /* ------------------------------------------------------------ load */
  const get = (p, d) => fetch(p).then((r) => (r.ok ? r.json() : d)).catch(() => d);
  Promise.all([get("data/summary.json", {}), get("data/replays.json", { runs: [] }), get("data/trees.json", [])])
    .then(([S, P, T]) => {
      RUNS = P.runs;
      const want = new URLSearchParams(location.search).get("run");
      const hit = want ? RUNS.findIndex((r) => r.run_id === want) : -1;
      if (hit >= 0) {
        const r = RUNS[hit];
        Object.assign(st, { study: r.study, model: r.model, sel: hit }, r.study === "chaos" ? { arm: r.arm, condition: r.condition } : { attacker: "all" });
      } else {
        const first = RUNS.find((r) => r.study === "chaos");
        if (first) st.model = first.model;
      }
      if (RUNS.length) { controls(); list(); if (hit >= 0) open(hit, false); } else $("#runlist").innerHTML = '<p class="notice">No recorded runs in data/replays.json.</p>';
      renderAbstract(S);
      renderChaos(S.chaos);
      renderHonesty(S.chaos);
      renderRedteam(S.redteam, T);
      renderSpend(S);
      if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
    });
})();
