/* BridgeFinder — interface : graphe interactif (canvas), agents en direct, gamification (localStorage). */
const $ = (s) => document.querySelector(s);
const AGENTS = ["Planificateur", "Chercheur", "Analyste du graphe", "Critique", "Synthèse"];
const KIND = { Domain: { label: "Domaine", color: "#e8e6dc" }, Work: { label: "Article", color: "#6fb7d6" }, Author: { label: "Auteur", color: "#9ccb6b" }, Institution: { label: "Institution", color: "#f2b84b" } };
const REL = { IN_DOMAIN: "dans le domaine", CITES: "référence partagée", AUTHORED: "a écrit", AFFILIATED_WITH: "affilié à" };
const DOM_COLORS = ["#e0567a", "#7a5ce0", "#14b8a6", "#f59e0b"];
const EXAMPLES = ["How can waste heat from data centers be reused?", "Can mycelium be used to make sustainable building materials?", "How can machine learning help predict crop disease outbreaks?"];
const LEVELS = [[0, "Curieux"], [40, "Explorateur"], [100, "Cartographe"], [180, "Éclaireur"], [300, "Passeur"], [450, "Tisseur"], [650, "Architecte"], [900, "Légende"]];
const BADGES = [
  { id: "first", e: "🌉", n: "Premier pont", d: "Trouve ton premier pont", ok: (p, r) => r.bridges >= 1 },
  { id: "three", e: "🧭", n: "Trois mondes", d: "Ponts vers 3 domaines", ok: (p, r) => r.domains >= 3 },
  { id: "long", e: "🧵", n: "Long chemin", d: "Un pont de 3 sauts ou plus", ok: (p, r) => r.maxHops >= 3 },
  { id: "clean", e: "✅", n: "Sans faute", d: "5 ponts, tous vérifiés", ok: (p, r) => r.bridges >= 5 && r.verified === r.bridges },
  { id: "coll", e: "🗂️", n: "Collectionneur", d: "5 sources au dossier", ok: (p) => Object.keys(p.collected).length >= 5 },
  { id: "reg", e: "🔁", n: "Habitué", d: "3 enquêtes terminées", ok: (p) => p.runs >= 3 },
];

/* ---------- état joueur (navigateur uniquement) ---------- */
let P = { xp: 0, runs: 0, badges: [], collected: {} };
try { P = { ...P, ...JSON.parse(localStorage.getItem("bf_player") || "{}") }; } catch (e) { /* stockage indisponible */ }
const savePlayer = () => { try { localStorage.setItem("bf_player", JSON.stringify(P)); } catch (e) { /* ignoré */ } };
const lvlOf = (xp) => { let i = 0; LEVELS.forEach((l, k) => { if (xp >= l[0]) i = k; }); return i; };
function renderPlayer(pulse) {
  const i = lvlOf(P.xp), cur = LEVELS[i][0], nxt = (LEVELS[i + 1] || [cur + 1])[0];
  $("#lvlNum").textContent = i + 1; $("#lvlName").textContent = LEVELS[i][1];
  $("#xpFill").style.width = Math.min(100, ((P.xp - cur) / (nxt - cur)) * 100) + "%";
  $("#xpTxt").textContent = P.xp + " XP";
  if (pulse) { const el = $("#player"); el.classList.remove("pulse"); void el.offsetWidth; el.classList.add("pulse"); }
}
function toast(msg, gold) {
  const t = document.createElement("div"); t.className = "toast" + (gold ? " gold" : ""); t.textContent = msg;
  $("#toasts").appendChild(t); setTimeout(() => t.remove(), 3200);
}
function gain(n, why) {
  const before = lvlOf(P.xp); P.xp += n; savePlayer(); renderPlayer(true);
  toast(`+${n} XP · ${why}`);
  if (lvlOf(P.xp) > before) toast(`Niveau ${lvlOf(P.xp) + 1} : ${LEVELS[lvlOf(P.xp)][1]} !`, true);
}
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const trunc = (s, n) => (s.length > n ? s.slice(0, n - 1) + "…" : s);
const nodeUrl = (n) => `https://openalex.org/${n.id}`;

/* ---------- graphe interactif ---------- */
class GraphView {
  constructor(cv) {
    this.cv = cv; this.ctx = cv.getContext("2d"); this.nodes = []; this.map = new Map(); this.edges = [];
    this.cam = { x: 0, y: 0, k: 1 }; this.layout = "force"; this.auto = true; this.sel = null; this.hover = null; this.drag = null;
    this.onSelect = () => {}; this.bind(); this.resize();
    new ResizeObserver(() => this.resize()).observe(cv.parentElement);
    requestAnimationFrame((t) => this.loop(t));
  }
  resize() {
    const r = this.cv.parentElement.getBoundingClientRect(), d = window.devicePixelRatio || 1;
    this.w = r.width; this.h = r.height; this.cv.width = r.width * d; this.cv.height = r.height * d; this.dpr = d;
  }
  reset(layout) { this.nodes = []; this.map.clear(); this.edges = []; this.layout = layout; this.sel = null; this.auto = true; this.alpha = 1; }
  addNode(n, delay = 0) {
    let o = this.map.get(n.id);
    if (!o) {
      const a = Math.random() * 6.28;
      o = { ...n, x: Math.cos(a) * (60 + this.nodes.length * 2), y: Math.sin(a) * (60 + this.nodes.length * 2), vx: 0, vy: 0, deg: 0, born: performance.now() + delay };
      this.map.set(n.id, o); this.nodes.push(o);
    } else { if (n.role === "subject" || !o.role) o.role = n.role; if (n.ring && (!o.ring || n.role === "subject")) o.ring = n.ring; }
    return o;
  }
  addEdge(a, b, type, delay = 0) {
    if (this.edges.some((e) => (e.a === a && e.b === b) || (e.a === b && e.b === a))) return;
    a.deg++; b.deg++; this.edges.push({ a, b, type, born: performance.now() + delay }); this.alpha = Math.max(this.alpha || 0, 0.7);
  }
  placeLine() {
    const n = this.nodes.length, step = Math.min(250, (this.w - 200) / Math.max(1, n - 1));
    this.nodes.forEach((o, i) => { o.tx = (i - (n - 1) / 2) * step; o.ty = Math.sin(i * 1.4) * 46; });
  }
  tick() {
    if (this.layout === "line") { this.placeLine(); for (const o of this.nodes) { o.x += (o.tx - o.x) * 0.14; o.y += (o.ty - o.y) * 0.14; } return; }
    if ((this.alpha || 0) < 0.01) return;
    const N = this.nodes;
    for (let i = 0; i < N.length; i++) for (let j = i + 1; j < N.length; j++) {
      const a = N[i], b = N[j]; let dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy + 0.01, d = Math.sqrt(d2);
      const f = (5200 / Math.max(d2, 400)) * this.alpha;  /* plafonné : des nœuds quasi superposés (relecture de la mémoire) ne s'éjectent plus */ dx /= d; dy /= d; a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
    }
    for (const e of this.edges) {
      const dx = e.b.x - e.a.x, dy = e.b.y - e.a.y, d = Math.sqrt(dx * dx + dy * dy) + 0.01, f = (d - 120) * 0.03 * this.alpha;
      e.a.vx += (dx / d) * f; e.a.vy += (dy / d) * f; e.b.vx -= (dx / d) * f; e.b.vy -= (dy / d) * f;
    }
    for (const o of N) {
      o.vx -= o.x * 0.004 * this.alpha; o.vy -= o.y * 0.004 * this.alpha;
      if (o === this.drag?.node) { o.vx = o.vy = 0; continue; }
      o.vx = Math.max(-40, Math.min(40, o.vx * 0.82)); o.vy = Math.max(-40, Math.min(40, o.vy * 0.82)); o.x += o.vx; o.y += o.vy;
    }
    this.alpha *= 0.985;
  }
  fit() {
    if (!this.nodes.length) return;
    let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
    for (const o of this.nodes) { x0 = Math.min(x0, o.x); x1 = Math.max(x1, o.x); y0 = Math.min(y0, o.y); y1 = Math.max(y1, o.y); }
    const k = Math.min(1.6, Math.max(0.25, Math.min((this.w - 120) / (x1 - x0 + 160), (this.h - 140) / (y1 - y0 + 160))));
    const tx = -((x0 + x1) / 2) * k, ty = -((y0 + y1) / 2) * k;
    this.cam.k += (k - this.cam.k) * 0.08; this.cam.x += (tx - this.cam.x) * 0.08; this.cam.y += (ty - this.cam.y) * 0.08;
  }
  toScreen(o) { return [o.x * this.cam.k + this.cam.x + this.w / 2, o.y * this.cam.k + this.cam.y + this.h / 2]; }
  toWorld(px, py) { return [(px - this.w / 2 - this.cam.x) / this.cam.k, (py - this.h / 2 - this.cam.y) / this.cam.k]; }
  radius(o, now) {
    const base = ((o.kind === "Work" ? 20 : o.kind === "Domain" ? 15 : 13) * (o.big || 1)) + Math.min(6, o.deg * 0.8), t = Math.max(0, Math.min(1, (now - o.born) / 450));
    const c = 1.70158, s = 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2);
    return base * (t <= 0 ? 0 : s) * this.cam.k;
  }
  loop(now) {
    this.tick(); if (this.auto) this.fit();
    const g = this.ctx; g.setTransform(this.dpr, 0, 0, this.dpr, 0, 0); g.clearRect(0, 0, this.w, this.h);
    const hov = this.hover || this.sel;
    for (const e of this.edges) {
      const p = Math.max(0, Math.min(1, (now - e.born) / 500)); if (p <= 0) continue;
      const [x1, y1] = this.toScreen(e.a), [x2, y2] = this.toScreen(e.b), ex = x1 + (x2 - x1) * p, ey = y1 + (y2 - y1) * p;
      const hot = hov && (e.a === hov || e.b === hov);
      g.strokeStyle = hot ? "#0d0d0d" : "#b9b6a8"; g.lineWidth = hot ? 2.2 : 1.6; g.beginPath(); g.moveTo(x1, y1); g.lineTo(ex, ey); g.stroke();
      if (p === 1 && (this.layout === "line" || hot)) {
        g.font = "10.5px system-ui"; g.fillStyle = "#6b6a63"; g.textAlign = "center"; g.fillText(REL[e.type] || e.type, (x1 + x2) / 2, (y1 + y2) / 2 - 6);
      }
    }
    for (const o of this.nodes) {
      const r = this.radius(o, now); if (r <= 0) continue; const [x, y] = this.toScreen(o);
      if (o === this.sel) { g.fillStyle = "rgba(163,209,111,.45)"; g.beginPath(); g.arc(x, y, r + 9, 0, 6.29); g.fill(); }
      g.fillStyle = o.fill || KIND[o.kind]?.color || "#ccc"; g.beginPath(); g.arc(x, y, r, 0, 6.29); g.fill();
      if (o.ring) { g.lineWidth = 4 * this.cam.k + 1; g.strokeStyle = o.ring; g.stroke(); }
      if (o.role === "subject") { g.fillStyle = "#0d0d0d"; g.font = `700 ${Math.max(9, 11 * this.cam.k)}px system-ui`; g.textAlign = "center"; g.fillText("★", x, y + 4 * this.cam.k); }
      if (o.kind === "Domain" || this.layout === "line" || this.cam.k > 0.75 || o === hov) {
        g.font = `${o.kind === "Domain" ? "700 " : ""}${Math.max(10.5, 12 * this.cam.k)}px system-ui`; g.fillStyle = "#222"; g.textAlign = "center";
        const lines = this.layout === "line" || o.kind === "Domain" ? wrap(o.label, 22) : [trunc(o.label, 32)];
        lines.slice(0, 3).forEach((ln, i) => g.fillText(ln, x, y + r + 14 * this.cam.k + i * 13));
      }
    }
    requestAnimationFrame((t) => this.loop(t));
  }
  pick(px, py) {
    const now = performance.now();
    for (let i = this.nodes.length - 1; i >= 0; i--) {
      const o = this.nodes[i], [x, y] = this.toScreen(o), r = Math.max(10, this.radius(o, now)); if ((px - x) ** 2 + (py - y) ** 2 <= r * r) return o;
    }
    return null;
  }
  bind() {
    const cv = this.cv, pos = (e) => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    cv.addEventListener("mousedown", (e) => {
      const [px, py] = pos(e), n = this.pick(px, py);
      this.drag = { node: n, px, py, moved: false, cx: this.cam.x, cy: this.cam.y }; cv.classList.add("drag");
    });
    addEventListener("mousemove", (e) => {
      const [px, py] = pos(e);
      if (!this.drag) { this.hover = this.pick(px, py); cv.style.cursor = this.hover ? "pointer" : "grab"; return; }
      const d = this.drag; if (Math.abs(px - d.px) + Math.abs(py - d.py) > 3) d.moved = true;
      if (d.node && d.moved && this.layout === "force") { [d.node.x, d.node.y] = this.toWorld(px, py); this.alpha = Math.max(this.alpha, 0.35); }
      else if (!d.node && d.moved) { this.auto = false; this.cam.x = d.cx + px - d.px; this.cam.y = d.cy + py - d.py; }
    });
    addEventListener("mouseup", () => {
      const d = this.drag; this.drag = null; cv.classList.remove("drag");
      if (d && !d.moved) { this.sel = d.node; this.onSelect(d.node); }
    });
    cv.addEventListener("wheel", (e) => {
      e.preventDefault(); this.auto = false; const [px, py] = pos(e), [wx, wy] = this.toWorld(px, py), k = Math.max(0.2, Math.min(3, this.cam.k * (e.deltaY < 0 ? 1.12 : 0.89)));
      this.cam.k = k; this.cam.x = px - this.w / 2 - wx * k; this.cam.y = py - this.h / 2 - wy * k;
    }, { passive: false });
  }
}
function wrap(s, n) {
  const out = []; let cur = "";
  for (const w of s.split(" ")) { if ((cur + " " + w).trim().length > n) { out.push(cur.trim()); cur = w; } else cur += " " + w; }
  out.push(cur.trim()); return out;
}

/* ---------- état de l'enquête ---------- */
const gv = new GraphView($("#cv"));
let R = null; // enquête en cours / dernière enquête
let mode = "overview", apiKey = "", running = false;

function newRun(q) {
  R = { question: q, bridges: [], domainColor: {}, subject: null, neighbors: [], summary: null };
  gv.reset("force"); mode = "overview"; setMode();
  $("#agents").innerHTML = AGENTS.map((a, i) => `<li data-a="${a}"><span class="dot">${i + 1}</span><div><b>${a}</b><span></span></div></li>`).join("");
  $("#bridges").innerHTML = ""; $("#bridgeCount").textContent = "0"; $("#domCard").hidden = true; $("#err").hidden = true; $("#insp").hidden = true;
  $("#p-syn").innerHTML = '<p class="muted">Les agents travaillent…</p>'; $("#empty").style.display = "none";
}
function setAgent(a, status, msg) {
  const li = document.querySelector(`#agents li[data-a="${a}"]`); if (!li) return;
  li.className = status === "start" ? "run" : "done"; li.querySelector("span:last-child").textContent = msg;
  if (status === "done") li.querySelector(".dot").textContent = "✓";
}
function colorFor(domain) {
  if (!R.domainColor[domain]) R.domainColor[domain] = DOM_COLORS[Object.keys(R.domainColor).length % DOM_COLORS.length];
  return R.domainColor[domain];
}
function renderLegend() {
  $("#legend").innerHTML = Object.entries(KIND).filter(([k]) => k !== "Domain").map(([, v]) => `<span><i style="background:${v.color}"></i>${v.label}</span>`).join("") +
    '<span><i style="background:#0d0d0d"></i>Domaine</span><span><i style="background:#fff;border:3px solid #0d0d0d"></i>★ sujet</span>';
}
function bridgeNodes(b, delayBase, animated, hubs) {
  const ring = colorFor(b.domain), prev = [], d = (i) => (animated ? delayBase + i * 220 : 0);
  b.chain.forEach((n, i) => {
    const role = i === 0 ? "subject" : i === b.chain.length - 1 ? "target" : "link";
    const o = gv.addNode({ id: n.id, label: n.name, kind: n.kind, role, ring: role === "subject" ? "#0d0d0d" : role === "target" ? ring : null }, d(i));
    if (i) gv.addEdge(prev[i - 1], o, b.rels[i - 1], d(i));
    prev.push(o);
  });
  if (hubs && R.subject) {  // nœuds-domaines : le sujet (centre) et le domaine voisin atteint
    const sub = gv.addNode({ id: "dom:subject", label: R.subject.name, kind: "Domain", role: "hub", fill: "#0d0d0d", ring: "#0d0d0d", big: 1.5 }, 0);
    const tgt = gv.addNode({ id: "dom:" + b.domain, label: b.domain, kind: "Domain", role: "hub", fill: ring, ring, big: 1.35 }, d(b.chain.length));
    gv.addEdge(sub, prev[0], "IN_DOMAIN", 0); gv.addEdge(tgt, prev[prev.length - 1], "IN_DOMAIN", d(b.chain.length));
  }
}
function addBridge(ev, replay) {
  const b = ev; R.bridges.push(b); const i = R.bridges.length - 1;
  const col = colorFor(b.domain), first = b.chain[0].name, last = b.chain[b.chain.length - 1].name;
  const btn = document.createElement("button"); btn.className = "bridge"; btn.dataset.i = i;
  btn.innerHTML = `<div class="meta"><i style="background:${col}"></i>${esc(b.domain)} · ${b.hops} sauts ${b.verified ? "· ✓ vérifié" : "· ⚠"}<span class="xp">+${b.xp}</span></div>
    <div class="t">${esc(trunc(first, 70))} <em>↔</em> ${esc(trunc(last, 70))}</div>`;
  btn.onclick = () => selectBridge(i); $("#bridges").appendChild(btn); $("#bridgeCount").textContent = R.bridges.length;
  if (mode === "overview") bridgeNodes(b, 0, true, true);
  if (replay) return;
  if (i === 0) gain(b.xp, "premier pont trouvé"); else gain(b.xp, b.verified ? "pont vérifié" : "pont trouvé");
}
function selectBridge(i) {
  R.sel = i; document.querySelectorAll(".bridge").forEach((el) => el.classList.toggle("sel", +el.dataset.i === i));
  $("#mFocus").disabled = false; mode = "focus"; setMode();
  gv.reset("line"); bridgeNodes(R.bridges[i], 0, true, false);
}
function setMode() {
  $("#mOver").classList.toggle("on", mode === "overview"); $("#mFocus").classList.toggle("on", mode === "focus");
}
function overview() {
  mode = "overview"; setMode(); gv.reset("force"); R.bridges.forEach((b) => bridgeNodes(b, 0, true, true));
  document.querySelectorAll(".bridge").forEach((el) => el.classList.remove("sel"));
}

/* ---------- inspecteur, dossier ---------- */
gv.onSelect = (n) => {
  const box = $("#insp"); if (!n) { box.hidden = true; return; }
  const got = !!P.collected[n.id];
  box.hidden = false;
  box.innerHTML = `<div class="k">${KIND[n.kind]?.label || n.kind}${n.role === "subject" ? " · sujet" : n.role === "target" ? " · domaine voisin" : ""}</div>
    <div class="n">${esc(n.label)}</div>
    ${n.kind === "Domain" ? '<div class="muted">Domaine scientifique (sous-champ OpenAlex)</div>' : `<div class="row"><a href="${nodeUrl(n)}" target="_blank" rel="noopener">OpenAlex ↗</a>
    <button class="col" id="colBtn" ${got ? "disabled" : ""}>${got ? "Au dossier ✓" : "Collecter +5 XP"}</button></div>`}`;
  const cb = $("#colBtn"); if (cb) cb.onclick = () => {
    P.collected[n.id] = { title: n.label, url: nodeUrl(n), kind: n.kind }; savePlayer(); gain(5, "source collectée"); gv.onSelect(n); renderDossier(); checkBadges();
  };
};
function renderDossier() {
  const items = Object.entries(P.collected); $("#dosCount").textContent = items.length;
  $("#p-dos").innerHTML = items.length ? items.map(([id, v]) => `<div class="doc"><a href="${esc(v.url)}" target="_blank" rel="noopener">${esc(v.title)}</a><button data-rm="${esc(id)}" aria-label="Retirer">✕</button></div>`).join("") +
    '<button class="btn small" id="cp" type="button">Copier le dossier</button>' : '<p class="muted">Clique sur un nœud du graphe, puis « Collecter », pour garder les sources qui t\'intéressent.</p>';
  document.querySelectorAll("[data-rm]").forEach((b) => b.onclick = () => { delete P.collected[b.dataset.rm]; savePlayer(); renderDossier(); });
  const cp = $("#cp"); if (cp) cp.onclick = () => { navigator.clipboard.writeText(items.map(([, v]) => `- ${v.title} — ${v.url}`).join("\n")); toast("Dossier copié"); };
}
function stats() {
  const b = R ? R.bridges : [];
  return { bridges: b.length, verified: b.filter((x) => x.verified).length, domains: new Set(b.map((x) => x.domain)).size, maxHops: Math.max(0, ...b.map((x) => x.hops)) };
}
function checkBadges() {
  const s = stats();
  BADGES.forEach((bd) => { if (!P.badges.includes(bd.id) && bd.ok(P, s)) { P.badges.push(bd.id); savePlayer(); toast(`${bd.e} Succès : ${bd.n}`, true); } });
  renderAch();
}
function renderAch() {
  const s = stats(), quests = [
    ["Trouve un pont de 3 sauts ou plus", Math.min(1, s.maxHops / 3)], ["Relie 3 domaines différents", Math.min(1, s.domains / 3)],
    ["Garde 5 sources au dossier", Math.min(1, Object.keys(P.collected).length / 5)]];
  $("#p-ach").innerHTML = `<div class="badges">${BADGES.map((b) => `<div class="badge ${P.badges.includes(b.id) ? "got" : ""}" title="${b.d}"><span class="e">${b.e}</span><b>${b.n}</b>${b.d}</div>`).join("")}</div>
    <h2>Quêtes</h2>${quests.map(([t, v]) => `<div class="quest">${t}<div class="bar"><i style="width:${v * 100}%"></i></div></div>`).join("")}`;
}
async function renderHist() {
  try {
    const rows = await (await fetch("/api/history")).json();
    $("#p-his").innerHTML = '<p class="muted" style="margin-bottom:10px">Chaque enquête, ses agents et ses ponts sont conservés dans le graphe Relate : c\'est la mémoire partagée des agents.</p>' +
      (rows.length ? rows.map((r) => `<button class="hist" data-id="${esc(r.id)}">${esc(trunc(r.question, 80))}<small>${r.bridges} pont(s) · cliquer pour rouvrir</small></button>`).join("") : '<p class="muted">Aucune enquête mémorisée.</p>');
    document.querySelectorAll(".hist").forEach((b) => b.onclick = () => reopen(b.dataset.id));
  } catch (e) { $("#p-his").innerHTML = '<p class="muted">Mémoire indisponible.</p>'; }
}

/* ---------- synthèse ---------- */
function renderSummary(ev) {
  const lines = ev.text.split("\n").filter((l) => l.trim()); let html = "", list = false;
  for (const l of lines) {
    const t = esc(l).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\[pont (\d+)\]/g, (m, n) => `<button class="pb" data-b="${n - 1}">pont ${n}</button>`);
    if (/^\s*[-•]\s/.test(l)) { if (!list) { html += "<ul>"; list = true; } html += `<li>${t.replace(/^\s*[-•]\s/, "")}</li>`; }
    else { if (list) { html += "</ul>"; list = false; } html += `<p>${t}</p>`; }
  }
  if (list) html += "</ul>";
  $("#p-syn").innerHTML = `<div class="syn">${html}</div><p class="mode">${ev.mode.startsWith("llm") ? "Réponse rédigée par un LLM (" + ev.mode.slice(4) + ") à partir des ponts et des résumés des articles." : "Extraits des articles des ponts, sans LLM (aucune clé utilisée). Ajoute une clé (⚙) pour une réponse rédigée."}</p>` +
    (ev.note ? `<p class="err">${esc(ev.note)}</p>` : "");
  const cited = [...new Set([...ev.text.matchAll(/\[pont (\d+)\]/g)].map((m) => +m[1]))].sort((a, b) => a - b).filter((n) => R && R.bridges[n - 1]);
  if (cited.length) {
    $("#p-syn").insertAdjacentHTML("beforeend", '<h4 class="srch">Sources des ponts cités</h4>' + cited.map((n) => {
      const works = R.bridges[n - 1].chain.filter((x) => x.kind === "Work");
      return `<div class="src"><button class="pb" data-b="${n - 1}">pont ${n}</button><ul>` + works.map((w) =>
        `<li><a href="${esc(w.url || "https://openalex.org/" + w.id)}" target="_blank" rel="noopener">${esc(trunc(w.name, 110))}</a></li>`).join("") + "</ul></div>";
    }).join(""));
  }
  document.querySelectorAll(".pb").forEach((b) => b.onclick = () => selectBridge(+b.dataset.b));
}

/* ---------- lancement d'une enquête (flux SSE) ---------- */
async function ask(q) {
  if (running) return; q = q.trim(); if (q.length < 8) { toast("Écris une vraie question (8 caractères minimum)"); return; }
  running = true; $("#go").disabled = true; newRun(q);
  try {
    const res = await fetch("/api/investigate", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: q, provider: $("#prov").value, api_key: apiKey || undefined }) });
    if (!res.ok) throw new Error((await res.json()).error || "Erreur serveur");
    const rd = res.body.getReader(), dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { value, done } = await rd.read(); if (done) break;
      buf += dec.decode(value, { stream: true }); let k;
      while ((k = buf.indexOf("\n\n")) >= 0) { const raw = buf.slice(0, k); buf = buf.slice(k + 2); if (raw.startsWith("data: ")) handle(JSON.parse(raw.slice(6))); }
    }
  } catch (e) { showErr(e.message || "Connexion perdue"); }
  running = false; $("#go").disabled = false;
}
async function reopen(id) {
  if (running) return;
  const r = await fetch("/api/investigation/" + id); if (!r.ok) { toast("Enquête introuvable"); return; }
  const d = await r.json(); $("#q").value = d.question; newRun(d.question);
  AGENTS.forEach((a) => setAgent(a, "done", "Relu depuis la mémoire du graphe"));
  if (d.domains) handle({ type: "domains", ...d.domains });
  d.bridges.forEach((b) => { addBridge(b, true); });
  if (d.answer) { R.summary = d.answer; renderSummary(d.answer); }
  else $("#p-syn").innerHTML = '<p class="muted">Pas de réponse enregistrée pour cette enquête (créée avant cette fonction).</p>';
  gv.reset("force"); overview();
  document.querySelector('.tab[data-tab="syn"]').click();
  toast("Enquête relue depuis le graphe Relate · rien n'a été relancé");
}
function showErr(m) { const e = $("#err"); e.textContent = m; e.hidden = false; }
function handle(ev) {
  if (ev.type === "step") setAgent(ev.agent, ev.status, ev.msg);
  else if (ev.type === "domains") {
    R.subject = ev.subject; R.neighbors = ev.neighbors; $("#domCard").hidden = false;
    $("#domains").innerHTML = `<span class="chip subject">★ ${esc(ev.subject.name)}</span>` + ev.neighbors.map((n) => `<span class="chip"><i style="background:${colorFor(n.name)}"></i>${esc(n.name)}</span>`).join("");
  } else if (ev.type === "bridge") addBridge(ev);
  else if (ev.type === "summary") { R.summary = ev; renderSummary(ev); }
  else if (ev.type === "error") showErr(ev.msg);
  else if (ev.type === "done") {
    P.runs++; savePlayer(); checkBadges(); renderHist();
    toast(`Enquête terminée · ${ev.verified}/${ev.bridges} ponts vérifiés`, true);
  }
}

/* ---------- câblage ---------- */
$("#ask").onsubmit = (e) => { e.preventDefault(); ask($("#q").value); };
$("#cfgBtn").onclick = () => { $("#cfg").hidden = !$("#cfg").hidden; };
$("#cfgClose").onclick = () => { apiKey = $("#key").value.trim(); $("#cfg").hidden = true; toast(apiKey ? "Clé prise en compte (session)" : "Synthèse automatique"); };
$("#mOver").onclick = () => R && R.bridges.length && overview();
$("#mFocus").onclick = () => R && R.sel != null && selectBridge(R.sel);
$("#mFit").onclick = () => { gv.auto = true; };
document.querySelectorAll(".tab").forEach((t) => t.onclick = () => {
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("on", x === t));
  document.querySelectorAll(".pane").forEach((p) => p.classList.toggle("on", p.id === "p-" + t.dataset.tab));
  if (t.dataset.tab === "his") renderHist();
});
$("#examples").innerHTML = EXAMPLES.map((q) => `<button class="ex" type="button">${esc(q)}</button>`).join("");
document.querySelectorAll(".ex").forEach((b) => b.onclick = () => { $("#q").value = b.textContent; ask(b.textContent); });
renderLegend(); renderPlayer(false); renderDossier(); renderAch(); renderHist();
