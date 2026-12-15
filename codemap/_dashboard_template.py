"""Template HTML do dashboard. Mantido em módulo próprio para não poluir a lógica."""

from __future__ import annotations

# Usamos placeholders no formato __NOME__ para não conflitar com as chaves de
# CSS e JS. A substituição é feita via str.replace em generate_html_report.
DASHBOARD_TEMPLATE = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root {
  --bg: #0d1117;
  --panel: #161b22;
  --panel-2: #1c2128;
  --border: #30363d;
  --text: #e6edf3;
  --muted: #8b949e;
  --accent: #58a6ff;
  --accent-soft: rgba(88, 166, 255, 0.15);
  --mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace;
  --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; height: 100%; }
body {
  background: var(--bg);
  color: var(--text);
  font-family: var(--sans);
  font-size: 14px;
  display: grid;
  grid-template-rows: auto auto 1fr;
  height: 100vh;
  overflow: hidden;
}
header {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 14px 20px;
  border-bottom: 1px solid var(--border);
  background: var(--panel);
}
.brand { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.brand h1 { font-size: 15px; margin: 0; font-weight: 600; letter-spacing: 0.2px; }
.brand .root { color: var(--muted); font-family: var(--mono); font-size: 11px; }
.search-wrap { margin-left: auto; display: flex; align-items: center; gap: 10px; }
.search-wrap input[type="search"] {
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 6px;
  color: var(--text);
  padding: 7px 12px;
  width: 280px;
  outline: none;
  font-family: var(--sans);
}
.search-wrap input[type="search"]:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
.search-count { color: var(--muted); font-size: 12px; white-space: nowrap; }
.toggle { color: var(--muted); font-size: 12px; display: flex; align-items: center; gap: 5px; cursor: pointer; user-select: none; }
.cards { display: flex; gap: 12px; padding: 14px 20px; overflow-x: auto; border-bottom: 1px solid var(--border); }
.card {
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 16px;
  min-width: 150px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.card .label { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.6px; }
.card .value { font-size: 22px; font-weight: 600; }
.card .value.mono { font-family: var(--mono); font-size: 13px; font-weight: 500; word-break: break-all; }
.card.critical .value.mono { color: #f85149; }
.card.clickable { cursor: pointer; }
.card.clickable:hover { border-color: var(--accent); }
.badge { color: #f85149; font-size: 12px; margin-left: 6px; }
main { display: grid; grid-template-columns: 1fr 360px; min-height: 0; overflow: hidden; }
#graph-area { position: relative; min-height: 0; }
#graph { position: absolute; inset: 0; }
.legend {
  position: absolute; left: 14px; bottom: 14px; z-index: 5;
  background: rgba(22, 27, 34, 0.92); border: 1px solid var(--border);
  border-radius: 8px; padding: 10px 12px; font-size: 11px; color: var(--muted);
  display: flex; flex-direction: column; gap: 5px; backdrop-filter: blur(4px);
}
.legend .row { display: flex; align-items: center; gap: 7px; }
.legend .dot { width: 10px; height: 10px; border-radius: 50%; flex: 0 0 auto; }
.toolbar { position: absolute; right: 14px; top: 14px; z-index: 5; display: flex; gap: 8px; }
.toolbar button {
  background: rgba(22, 27, 34, 0.92); border: 1px solid var(--border); color: var(--text);
  border-radius: 6px; padding: 6px 11px; cursor: pointer; font-size: 12px;
}
.toolbar button:hover { border-color: var(--accent); color: var(--accent); }
#offline-banner {
  position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%);
  z-index: 6; display: none; text-align: center; max-width: 420px;
  background: var(--panel); border: 1px solid #d29922; border-radius: 10px; padding: 20px 24px;
}
#offline-banner h2 { margin: 0 0 8px; font-size: 15px; color: #d29922; }
#offline-banner p { margin: 0 0 12px; color: var(--muted); font-size: 12px; line-height: 1.5; }
#offline-banner button { background: var(--accent-soft); border: 1px solid var(--accent); color: var(--accent); border-radius: 6px; padding: 7px 14px; cursor: pointer; }
aside {
  border-left: 1px solid var(--border); background: var(--panel);
  overflow-y: auto; padding: 16px; min-height: 0;
}
aside h2 { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.7px; margin: 0 0 10px; }
.inspector-empty { color: var(--muted); font-size: 13px; }
.path-row { display: flex; align-items: flex-start; gap: 8px; }
.path { font-family: var(--mono); font-size: 12px; word-break: break-all; flex: 1; }
.copy-btn { background: transparent; border: 1px solid var(--border); color: var(--muted); border-radius: 5px; padding: 2px 7px; cursor: pointer; font-size: 11px; }
.copy-btn:hover { color: var(--accent); border-color: var(--accent); }
.score-row { display: flex; align-items: center; gap: 8px; margin: 12px 0; flex-wrap: wrap; }
.score-badge { border-radius: 999px; padding: 3px 11px; font-size: 12px; font-weight: 600; color: #0d1117; }
.metric { color: var(--muted); font-size: 12px; }
.section { margin-top: 16px; border-top: 1px solid var(--border); padding-top: 12px; }
.section > .head { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.6px; margin-bottom: 8px; }
.entry { margin-bottom: 8px; font-size: 12px; }
.entry .name { font-family: var(--mono); color: var(--accent); }
.entry .params { color: var(--muted); font-family: var(--mono); font-size: 11px; word-break: break-all; }
.entry .line { color: #484f58; font-size: 10px; }
.method { padding-left: 12px; }
.link-list { display: flex; flex-direction: column; gap: 5px; }
.link {
  font-family: var(--mono); font-size: 11px; color: var(--text); cursor: pointer;
  padding: 5px 8px; border-radius: 5px; background: var(--panel-2);
  border: 1px solid transparent; word-break: break-all; text-align: left;
  width: 100%;
}
.link:hover { border-color: var(--accent); color: var(--accent); }
.error-note { color: #f85149; font-size: 12px; background: rgba(248, 81, 73, 0.08); border: 1px solid rgba(248, 81, 73, 0.3); border-radius: 6px; padding: 8px 10px; }
#file-list { display: none; flex-direction: column; gap: 6px; padding: 14px 20px; overflow-y: auto; }
#file-list .item {
  display: flex; align-items: center; gap: 10px; background: var(--panel);
  border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px; cursor: pointer; text-align: left; width: 100%;
}
#file-list .item:hover { border-color: var(--accent); }
#file-list .item .nm { font-family: var(--mono); font-size: 12px; flex: 1; word-break: break-all; }
#file-list .item .sc { font-size: 12px; font-weight: 600; }
#file-list .item .dir { color: var(--muted); font-size: 11px; }
.offline #graph-area { display: none; }
.offline main { grid-template-columns: 1fr 360px; }
.offline #file-list { display: flex; }
@media (max-width: 820px) {
  main { grid-template-columns: 1fr; grid-template-rows: 1fr 45vh; }
  aside { border-left: none; border-top: 1px solid var(--border); }
  .search-wrap input[type="search"] { width: 160px; }
}
.vis-tooltip {
  background: var(--panel) !important; border: 1px solid var(--border) !important;
  color: var(--text) !important; font-family: var(--mono) !important; font-size: 11px !important;
  border-radius: 6px !important; padding: 6px 9px !important;
}
</style>
</head>
<body>
<header>
  <div class="brand">
    <h1>🗺️ CodeMap <span class="badge" id="error-badge"></span></h1>
    <span class="root" id="root-path"></span>
  </div>
  <div class="search-wrap">
    <label class="toggle"><input type="checkbox" id="hide-toggle"> Ocultar não correspondentes</label>
    <input type="search" id="search" placeholder="Buscar arquivo… ( / )" aria-label="Buscar arquivo pelo nome ou caminho" autocomplete="off">
    <span class="search-count" id="search-count"></span>
  </div>
</header>

<section class="cards" id="cards"></section>

<main>
  <div id="graph-area">
    <div id="graph" role="img" aria-label="Grafo de dependências do projeto"></div>
    <div class="toolbar">
      <button id="btn-fit" type="button">Reajustar</button>
      <button id="btn-physics" type="button">Física: on</button>
    </div>
    <div class="legend" id="legend"></div>
    <div id="offline-banner">
      <h2>⚠️ Não foi possível carregar a biblioteca de grafos</h2>
      <p>Você parece estar sem conexão com a internet. Os dados abaixo continuam disponíveis: use a lista de arquivos e o painel de inspeção normalmente.</p>
      <button id="btn-retry" type="button">Tentar novamente</button>
    </div>
  </div>
  <aside aria-label="Painel de inspeção">
    <h2>Inspector</h2>
    <div id="inspector"><p class="inspector-empty">Selecione um arquivo no grafo.</p></div>
  </aside>
</main>

<div id="file-list" aria-label="Lista de arquivos (modo offline)"></div>

<script id="codemap-data" type="application/json">__DATA__</script>
<script src="__CDN__" onerror="window.__visFailed = true;"></script>
<script>
(function () {
  "use strict";
  const DATA = JSON.parse(document.getElementById("codemap-data").textContent);
  const byId = Object.create(null);
  DATA.nodes.forEach(function (n) { byId[n.id] = n; });

  // ---- Helpers ----------------------------------------------------------
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }
  function norm(s) { return (s || "").toLowerCase().normalize("NFD").replace(/[\\u0300-\\u036f]/g, ""); }

  // ---- Cards de resumo --------------------------------------------------
  const s = DATA.stats;
  const cardDefs = [
    { label: "Arquivos válidos", value: s.files, badge: s.errors ? s.errors + " erro(s)" : "" },
    { label: "Classes", value: s.classes },
    { label: "Funções (incl. métodos)", value: s.functions },
    { label: "Conexões internas", value: s.edges }
  ];
  const cards = document.getElementById("cards");
  cardDefs.forEach(function (c) {
    const card = el("div", "card");
    const label = el("div", "label", c.label);
    const value = el("div", "value", c.value);
    if (c.badge) value.appendChild(el("span", "badge", c.badge));
    card.appendChild(label); card.appendChild(value);
    cards.appendChild(card);
  });
  if (s.top_file) {
    const card = el("div", "card critical clickable");
    card.title = "Ir para o arquivo mais crítico";
    card.appendChild(el("div", "label", "Mais crítico"));
    card.appendChild(el("div", "value mono", s.top_file.path));
    card.addEventListener("click", function () { selectNode(s.top_file.path, true); });
    cards.appendChild(card);
  }
  document.getElementById("root-path").textContent = DATA.project.root;
  if (s.errors) document.getElementById("error-badge").textContent = "• " + s.errors + " com erro de análise";

  // ---- Legenda ----------------------------------------------------------
  const legend = document.getElementById("legend");
  [["#388bfd", "Sem dependentes (0)"], ["#3fb950", "Baixa"], ["#d29922", "Média"],
   ["#f0883e", "Alta"], ["#f85149", "Crítica (máx.)"], ["#6e7681", "Erro de análise"]]
    .forEach(function (pair) {
      const row = el("div", "row");
      const dot = el("span", "dot"); dot.style.background = pair[0];
      row.appendChild(dot); row.appendChild(el("span", null, pair[1]));
      legend.appendChild(row);
    });
  legend.appendChild(el("div", "row", "Tamanho = criticidade"));

  // ---- Inspector --------------------------------------------------------
  const inspector = document.getElementById("inspector");
  function linkedList(title, paths) {
    const section = el("div", "section");
    section.appendChild(el("div", "head", title));
    if (!paths || !paths.length) {
      section.appendChild(el("div", "metric", "Nenhum"));
      return section;
    }
    const list = el("div", "link-list");
    paths.forEach(function (p) {
      const btn = el("button", "link", p);
      btn.type = "button";
      btn.addEventListener("click", function () { selectNode(p, true); });
      list.appendChild(btn);
    });
    section.appendChild(list);
    return section;
  }
  function entryRow(name, params, line) {
    const wrap = el("div", "entry");
    wrap.appendChild(el("span", "name", name));
    if (params !== undefined && params !== null && params !== "") {
      wrap.appendChild(el("span", "params", "(" + params + ")"));
    }
    if (line) wrap.appendChild(el("span", "line", "  L" + line));
    return wrap;
  }
  function renderInspector(node) {
    inspector.textContent = "";
    const pathRow = el("div", "path-row");
    pathRow.appendChild(el("div", "path", node.id));
    const copy = el("button", "copy-btn", "copiar");
    copy.type = "button";
    copy.addEventListener("click", function () {
      if (navigator.clipboard) navigator.clipboard.writeText(node.id);
      copy.textContent = "copiado";
      setTimeout(function () { copy.textContent = "copiar"; }, 1500);
    });
    pathRow.appendChild(copy);
    inspector.appendChild(pathRow);

    if (node.error) {
      const note = el("div", "error-note", "Erro de análise: " + node.error);
      note.style.marginTop = "12px";
      inspector.appendChild(note);
    }

    const scoreRow = el("div", "score-row");
    const badge = el("span", "score-badge", node.band + " · " + node.score.toFixed(1));
    badge.style.background = node.color;
    scoreRow.appendChild(badge);
    scoreRow.appendChild(el("span", "metric", node.direct + " dependentes diretos"));
    scoreRow.appendChild(el("span", "metric", "· " + node.transitive + " transitivos"));
    inspector.appendChild(scoreRow);

    if (node.classes && node.classes.length) {
      const section = el("div", "section");
      section.appendChild(el("div", "head", "Classes"));
      node.classes.forEach(function (c) {
        const block = el("div", "entry");
        block.appendChild(entryRow("class " + c.name, null, c.line));
        c.methods.forEach(function (m) {
          const row = el("div", "method");
          row.appendChild(entryRow("def " + m.name, m.params, m.line));
          block.appendChild(row);
        });
        section.appendChild(block);
      });
      inspector.appendChild(section);
    }

    if (node.functions && node.functions.length) {
      const section = el("div", "section");
      section.appendChild(el("div", "head", "Funções"));
      node.functions.forEach(function (f) { section.appendChild(entryRow("def " + f.name, f.params, f.line)); });
      inspector.appendChild(section);
    }

    inspector.appendChild(linkedList("Importa (" + node.imports_from.length + ")", node.imports_from));
    inspector.appendChild(linkedList("Importado por (" + node.imported_by.length + ")", node.imported_by));
  }

  // ---- Lista (modo offline e busca) ------------------------------------
  const fileList = document.getElementById("file-list");
  DATA.nodes.forEach(function (node) {
    const item = el("button", "item");
    item.type = "button";
    item.dataset.id = node.id;
    item.dataset.search = norm(node.id);
    const dot = el("span", "dot"); dot.style.cssText = "width:10px;height:10px;border-radius:50%;flex:0 0 auto;background:" + node.color;
    item.appendChild(dot);
    item.appendChild(el("span", "nm", node.id));
    item.appendChild(el("span", "sc", node.score.toFixed(1)));
    item.addEventListener("click", function () { selectNode(node.id, true); });
    fileList.appendChild(item);
  });

  // ---- Grafo (Vis-Network) ---------------------------------------------
  let network = null;
  let nodesDS = null;
  let selectedId = null;
  const haveVis = (typeof vis !== "undefined") && !window.__visFailed;

  function buildNetwork() {
    const nodes = new vis.DataSet(DATA.nodes.map(function (n) {
      return {
        id: n.id, label: n.label, value: n.score, size: n.size,
        title: n.id + "\\nscore: " + n.score.toFixed(1) + " · " + n.direct + " dependentes",
        color: nodeColors(n)
      };
    }));
    const edges = new vis.DataSet(DATA.edges.map(function (e) {
      return { from: e.from, to: e.to, arrows: "to" };
    }));
    nodesDS = nodes;
    const options = {
      nodes: { shape: "dot", borderWidth: 1, font: { color: "#e6edf3", size: 12, face: "ui-monospace, monospace" } },
      edges: { color: { color: "#484f58", highlight: "#58a6ff", hover: "#58a6ff" }, smooth: { type: "continuous" }, width: 1 },
      interaction: { hover: true, tooltipDelay: 150, navigationButtons: false, keyboard: false },
      physics: {
        solver: "forceAtlas2Based",
        forceAtlas2Based: { gravitationalConstant: -60, springLength: 120, springConstant: 0.08 },
        stabilization: { enabled: true, iterations: 400, fit: true }
      },
      layout: { improvedLayout: !DATA.large_graph }
    };
    network = new vis.Network(document.getElementById("graph"), { nodes: nodes, edges: edges }, options);
    network.on("click", function (params) {
      if (params.nodes.length) { selectNode(params.nodes[0], false); }
      else { selectedId = null; renderEmpty(); resetHighlight(); }
    });
    network.on("doubleClick", function (params) {
      if (params.nodes.length) { network.focus(params.nodes[0], { scale: 1.4, animation: true }); }
    });
  }
  function nodeColors(n) {
    const base = n.error ? "#6e7681" : n.color;
    if (selectedId === n.id) {
      return { background: base, border: "#58a6ff", highlight: { background: base, border: "#58a6ff" } };
    }
    return { background: base, border: "#0d1117", highlight: { background: base, border: "#58a6ff" } };
  }
  function refreshColors() {
    if (!nodesDS) return;
    DATA.nodes.forEach(function (n) { nodesDS.update({ id: n.id, color: nodeColors(n) }); });
  }
  function renderEmpty() { inspector.textContent = ""; inspector.appendChild(el("p", "inspector-empty", "Selecione um arquivo no grafo.")); }

  // ---- Seleção ----------------------------------------------------------
  function selectNode(id, center) {
    if (!byId[id]) return;
    selectedId = id;
    renderInspector(byId[id]);
    refreshColors();
    if (network) {
      network.selectNodes([id]);
      if (center) network.focus(id, { scale: 1.4, animation: true });
    }
    document.querySelectorAll("#file-list .item").forEach(function (it) {
      it.style.borderColor = it.dataset.id === id ? "#58a6ff" : "";
    });
  }

  // ---- Busca ------------------------------------------------------------
  const search = document.getElementById("search");
  const countLabel = document.getElementById("search-count");
  const hideToggle = document.getElementById("hide-toggle");
  let timer = null;

  function applySearch(term, hideMatches) {
    const raw = term.trim();
    const q = norm(raw);
    let matched = 0;
    const updates = [];
    DATA.nodes.forEach(function (n) {
      const hit = !q || norm(n.id).indexOf(q) !== -1;
      if (hit) matched++;
      if (hideMatches) updates.push({ id: n.id, hidden: !hit });
      else updates.push({ id: n.id, color: hit || !q ? nodeColors(n) : { background: "#21262d", border: "#21262d" } });
      const item = fileList.querySelector('.item[data-id="' + CSS.escape(n.id) + '"]');
      if (item) item.style.display = (hideMatches && !hit) ? "none" : "";
    });
    if (nodesDS) nodesDS.update(updates);
    countLabel.textContent = q ? matched + " de " + DATA.nodes.length : "";
    if (q && matched) {
      const first = DATA.nodes.find(function (n) { return norm(n.id).indexOf(q) !== -1; });
      if (first && hideMatches) setHighlightLabel(first.id);
    }
  }
  function setHighlightLabel(id) { selectedId = id; refreshColors(); }
  function resetHighlight() { selectedId = null; refreshColors(); }

  search.addEventListener("input", function () {
    clearTimeout(timer);
    timer = setTimeout(function () { applySearch(search.value, hideToggle.checked); }, 80);
  });
  hideToggle.addEventListener("change", function () { applySearch(search.value, hideToggle.checked); });
  search.addEventListener("keydown", function (event) {
    if (event.key === "Escape") { search.value = ""; applySearch("", hideToggle.checked); }
    if (event.key === "Enter") {
      const q = norm(search.value.trim());
      const first = DATA.nodes.find(function (n) { return norm(n.id).indexOf(q) !== -1; });
      if (first) selectNode(first.id, true);
    }
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "/" && document.activeElement !== search) { event.preventDefault(); search.focus(); }
  });

  // ---- Toolbar ----------------------------------------------------------
  document.getElementById("btn-retry").addEventListener("click", function () { window.location.reload(); });
  document.getElementById("btn-fit").addEventListener("click", function () { if (network) network.fit({ animation: true }); });
  document.getElementById("btn-physics").addEventListener("click", function () {
    if (!network) return;
    const next = !network.physics.options.enabled;
    network.setOptions({ physics: { enabled: next } });
    this.textContent = "Física: " + (next ? "on" : "off");
  });

  // ---- Inicialização ----------------------------------------------------
  if (haveVis) {
    buildNetwork();
    applySearch("", false);
  } else {
    document.body.classList.add("offline");
    document.getElementById("offline-banner").style.display = "block";
    applySearch("", false);
  }
})();
</script>
</body>
</html>
"""
