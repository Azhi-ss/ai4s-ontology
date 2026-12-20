"""Static CSS and client-side JavaScript assets for Offline Atlas HTML snapshots (ADR 0002)."""

from __future__ import annotations

from workbench.meta_schema.html_template_css import OFFLINE_ATLAS_CSS

OFFLINE_ATLAS_JS = r"""(function() {
  const rawEl = document.getElementById("ontology-data");
  const DATA = JSON.parse(rawEl ? rawEl.textContent : "{}");
  const rows = Array.isArray(DATA.rows) ? DATA.rows : [];
  const sources = Array.isArray(DATA.sources) ? DATA.sources : [];
  const byCode = Object.create(null);
  rows.forEach(r => { byCode[r.code] = r; });
  const sourceById = Object.create(null);
  sources.forEach(s => { sourceById[s.id] = s; });

  const state = {
    search: "",
    module: "",
    kind: "",
    showDeprecated: false,
    graphMode: "all",
    selectedCode: rows.length ? rows[0].code : null,
    inspectorTab: "detail",
  };

  const searchInput = document.getElementById("search-input");
  const moduleFilter = document.getElementById("module-filter");
  const kindFilter = document.getElementById("kind-filter");
  const toggleDep = document.getElementById("toggle-deprecated");
  const matchCountEl = document.getElementById("match-count");
  const catalogListEl = document.getElementById("catalog-list");
  const inspectorBodyEl = document.getElementById("inspector-body");
  const chartContainer = document.getElementById("chart");

  // Populate module filter
  const modules = Array.from(new Set(rows.map(r => r.module).filter(Boolean))).sort();
  modules.forEach(mod => {
    const opt = document.createElement("option");
    opt.value = mod;
    opt.textContent = mod;
    moduleFilter.appendChild(opt);
  });

  function isDeprecated(row) {
    return row && row.lifecycle_status === "deprecated";
  }

  function filteredRows() {
    const q = state.search.trim().toLowerCase();
    return rows.filter(r => {
      if (!state.showDeprecated && isDeprecated(r)) return false;
      if (state.module && r.module !== state.module) return false;
      if (state.kind && r.kind !== state.kind) return false;
      if (!q) return true;
      const hay = [r.code, r.label, r.project_definition, r.module, r.why_needed].join(" ").toLowerCase();
      return hay.includes(q);
    });
  }

  function renderCatalog() {
    const list = filteredRows();
    matchCountEl.textContent = list.length + " 项";
    catalogListEl.textContent = "";
    list.forEach(r => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "term-item" + (isDeprecated(r) ? " is-deprecated" : "");
      btn.setAttribute("aria-pressed", r.code === state.selectedCode ? "true" : "false");

      const dot = document.createElement("span");
      dot.className = "dot " + r.kind + (isDeprecated(r) ? " deprecated" : "");
      btn.appendChild(dot);

      const textWrap = document.createElement("span");
      const title = document.createElement("span");
      title.className = "term-title";
      title.textContent = r.label || r.code;
      const sub = document.createElement("span");
      sub.className = "term-sub";
      sub.textContent = r.code + (r.module ? " · " + r.module : "");
      textWrap.appendChild(title);
      textWrap.appendChild(sub);
      btn.appendChild(textWrap);

      btn.addEventListener("click", () => {
        state.selectedCode = r.code;
        state.inspectorTab = "detail";
        syncTabButtons();
        renderAll();
      });
      catalogListEl.appendChild(btn);
    });
  }

  function addSection(parent, labelText, buildFn) {
    const sec = document.createElement("div");
    sec.className = "section";
    const lbl = document.createElement("div");
    lbl.className = "section-label";
    lbl.textContent = labelText;
    sec.appendChild(lbl);
    buildFn(sec);
    parent.appendChild(sec);
  }

  function renderInspector() {
    inspectorBodyEl.textContent = "";
    if (state.inspectorTab === "sources") {
      addSection(inspectorBodyEl, "来源台账 (" + sources.length + ")", sec => {
        if (!sources.length) {
          const p = document.createElement("p");
          p.textContent = "当前版本暂无登记来源。";
          sec.appendChild(p);
          return;
        }
        sources.forEach(s => {
          const card = document.createElement("div");
          card.className = "quote-card";
          const meta = document.createElement("div");
          meta.className = "quote-meta";
          meta.textContent = "[" + s.id + "] " + (s.kind || "") + (s.doi ? " · DOI: " + s.doi : "");
          const title = document.createElement("div");
          title.textContent = s.name || s.id;
          card.appendChild(meta);
          card.appendChild(title);
          if (s.reading_status) {
            const rs = document.createElement("div");
            rs.className = "quote-meta";
            rs.textContent = s.reading_status;
            card.appendChild(rs);
          }
          sec.appendChild(card);
        });
      });
      return;
    }

    if (state.inspectorTab === "rules") {
      addSection(inspectorBodyEl, "领域抽取与建模规则", sec => {
        const pre = document.createElement("pre");
        pre.className = "rules-pre";
        pre.textContent = DATA.domain_rules || "（无 domain-rules.txt）";
        sec.appendChild(pre);
      });
      return;
    }

    const list = filteredRows();
    const term = state.selectedCode ? byCode[state.selectedCode] : null;
    if (!term) {
      const p = document.createElement("p");
      p.textContent = list.length === 0
        ? "当前筛选条件下无匹配词项，已清空详情面板；请调整关键词或模块筛选条件。"
        : "请在左侧目录或中间图谱中选择一个本体词项。";
      inspectorBodyEl.appendChild(p);
      return;
    }

    addSection(inspectorBodyEl, "基本信息", sec => {
      const h = document.createElement("h3");
      h.style.margin = "0 0 6px";
      h.textContent = (term.label || term.code) + " (" + term.code + ")";
      sec.appendChild(h);

      const badges = document.createElement("div");
      const kindBadge = document.createElement("span");
      kindBadge.className = "badge";
      kindBadge.textContent = term.kind;
      badges.appendChild(kindBadge);

      if (term.module) {
        const modBadge = document.createElement("span");
        modBadge.className = "badge";
        modBadge.textContent = term.module;
        badges.appendChild(modBadge);
      }
      if (isDeprecated(term)) {
        const depBadge = document.createElement("span");
        depBadge.className = "badge dep";
        depBadge.textContent = "已废弃" + (term.replaced_by ? " → " + term.replaced_by : "");
        badges.appendChild(depBadge);
      }
      sec.appendChild(badges);

      if (term.iri) {
        const iriEl = document.createElement("div");
        iriEl.className = "term-sub";
        iriEl.textContent = "IRI: " + term.iri;
        sec.appendChild(iriEl);
      }
      if (term.status || term.adoption_status) {
        const stEl = document.createElement("div");
        stEl.className = "term-sub";
        stEl.textContent = "采纳状态: " + (term.adoption_status || term.status);
        sec.appendChild(stEl);
      }
    });

    addSection(inspectorBodyEl, "定义与建模依据", sec => {
      const def = document.createElement("p");
      def.style.margin = "0 0 8px";
      def.textContent = term.project_definition || "（无定义）";
      sec.appendChild(def);
      if (term.why_needed) {
        const why = document.createElement("p");
        why.style.margin = "0";
        why.style.color = "var(--ink-muted)";
        why.style.fontSize = "12px";
        why.textContent = "建模理由: " + term.why_needed;
        sec.appendChild(why);
      }
    });

    addSection(inspectorBodyEl, "结构约束", sec => {
      const lines = [];
      if (term.local_parent) lines.push("上位类: " + term.local_parent);
      if (term.allowed_source_classes && term.allowed_source_classes.length)
        lines.push("源端实体: " + term.allowed_source_classes.join(", "));
      if (term.allowed_target_classes && term.allowed_target_classes.length)
        lines.push("目标实体: " + term.allowed_target_classes.join(", "));
      if (term.owner_classes && term.owner_classes.length)
        lines.push("所属实体: " + term.owner_classes.join(", "));
      if (term.datatype_or_vocabulary) lines.push("数据类型: " + term.datatype_or_vocabulary);
      if (term.units && term.units.length) lines.push("单位: " + term.units.join(", "));
      const p = document.createElement("div");
      p.style.fontSize = "12px";
      p.textContent = lines.length ? lines.join(" | ") : "顶层概念或无额外端点限制";
      sec.appendChild(p);
    });

    addSection(inspectorBodyEl, "证据引句 (" + (term.evidence ? term.evidence.length : 0) + ")", sec => {
      if (term.source_note) {
        const sn = document.createElement("div");
        sn.className = "term-sub";
        sn.style.marginBottom = "8px";
        sn.textContent = "来源出处摘记: " + term.source_note;
        sec.appendChild(sn);
      }
      const evs = Array.isArray(term.evidence) ? term.evidence : [];
      if (!evs.length) {
        const empty = document.createElement("div");
        empty.className = "term-sub";
        empty.textContent = "暂无结构化引句。";
        sec.appendChild(empty);
        return;
      }
      evs.forEach(ev => {
        const card = document.createElement("div");
        card.className = "quote-card";
        const src = sourceById[ev.source_id];
        const isSummary = ev.quote_kind === "source_summary" || ev.source_id === "S0";
        const badgeLabel = isSummary ? " [来源摘要]" : " [原文引句]";
        const meta = document.createElement("div");
        meta.className = "quote-meta";
        meta.textContent = (src ? src.name : ev.source_id) + badgeLabel + (ev.location ? " · " + ev.location : "") + (ev.doi ? " · " + ev.doi : "");
        const quote = document.createElement("div");
        const rawQuote = ev.quote || "";
        quote.textContent = rawQuote ? (isSummary ? rawQuote : "“" + rawQuote + "”") : "（无原文摘录）";
        card.appendChild(meta);
        card.appendChild(quote);
        const reasonText = (ev.modeling_reason || ev.role || "").trim();
        if (reasonText) {
          const reasonEl = document.createElement("div");
          reasonEl.className = "quote-meta";
          reasonEl.textContent = "角色与建模理由：" + reasonText;
          card.appendChild(reasonEl);
        }
        sec.appendChild(card);
      });
    });
  }

  function cssVar(name, fallback) {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name);
    return (v && v.trim()) || fallback;
  }

  function buildGraphData() {
    const visible = filteredRows();
    const visibleSet = new Set(visible.map(r => r.code));
    const colorMap = {
      entity: cssVar("--entity", ""),
      relation: cssVar("--relation", ""),
      attribute: cssVar("--attribute", ""),
      parameter: cssVar("--parameter", ""),
    };
    const depColor = cssVar("--deprecated", "");
    const inkColor = cssVar("--ink", "");
    const panelColor = cssVar("--panel", "");

    const nodes = [];
    const links = [];

    visible.forEach(r => {
      if (state.graphMode === "inheritance" && r.kind !== "entity") return;
      if (state.graphMode === "relations" && r.kind !== "entity" && r.kind !== "relation") return;
      const isSelected = r.code === state.selectedCode;
      nodes.push({
        id: r.code,
        name: r.label || r.code,
        value: r.kind,
        symbolSize: isSelected ? 26 : (r.kind === "entity" ? 18 : 13),
        itemStyle: {
          color: isDeprecated(r) ? depColor : (colorMap[r.kind] || colorMap.entity),
          borderColor: isSelected ? inkColor : panelColor,
          borderWidth: isSelected ? 2.5 : 1.5,
        },
      });
    });

    const nodeIds = new Set(nodes.map(n => n.id));

    visible.forEach(r => {
      if (r.kind === "entity" && r.local_parent && nodeIds.has(r.code) && nodeIds.has(r.local_parent)) {
        if (state.graphMode !== "relations") {
          links.push({ source: r.code, target: r.local_parent, value: "subClassOf" });
        }
      }
      if (r.kind === "relation" && state.graphMode !== "inheritance") {
        (r.allowed_source_classes || []).forEach(s => {
          if (nodeIds.has(s) && nodeIds.has(r.code)) links.push({ source: s, target: r.code, value: "source" });
        });
        (r.allowed_target_classes || []).forEach(t => {
          if (nodeIds.has(t) && nodeIds.has(r.code)) links.push({ source: r.code, target: t, value: "target" });
        });
      }
      if ((r.kind === "attribute" || r.kind === "parameter") && state.graphMode === "all") {
        (r.owner_classes || []).forEach(o => {
          if (nodeIds.has(o) && nodeIds.has(r.code)) links.push({ source: o, target: r.code, value: r.kind });
        });
      }
    });

    return { nodes, links };
  }

  let chartInstance = null;

  function renderSvgFallback(nodes, links) {
    chartContainer.textContent = "";
    const width = Math.max(chartContainer.clientWidth || 640, 480);
    const height = Math.max(chartContainer.clientHeight || 460, 420);
    const svgNS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
    svg.setAttribute("width", "100%");
    svg.setAttribute("height", "100%");

    const pos = Object.create(null);
    const cx = width / 2;
    const cy = height / 2;
    const radius = Math.min(width, height) * 0.36;
    nodes.forEach((n, idx) => {
      const angle = (2 * Math.PI * idx) / Math.max(nodes.length, 1);
      pos[n.id] = {
        x: cx + radius * Math.cos(angle),
        y: cy + radius * Math.sin(angle),
      };
    });

    links.forEach(l => {
      const a = pos[l.source];
      const b = pos[l.target];
      if (!a || !b) return;
      const line = document.createElementNS(svgNS, "line");
      line.setAttribute("x1", a.x);
      line.setAttribute("y1", a.y);
      line.setAttribute("x2", b.x);
      line.setAttribute("y2", b.y);
      line.setAttribute("stroke", cssVar("--edge-svg", ""));
      line.setAttribute("stroke-width", "1.2");
      svg.appendChild(line);
    });

    nodes.forEach(n => {
      const p = pos[n.id];
      const g = document.createElementNS(svgNS, "g");
      g.style.cursor = "pointer";
      g.addEventListener("click", () => {
        state.selectedCode = n.id;
        state.inspectorTab = "detail";
        syncTabButtons();
        renderAll();
      });

      const c = document.createElementNS(svgNS, "circle");
      c.setAttribute("cx", p.x);
      c.setAttribute("cy", p.y);
      c.setAttribute("r", n.id === state.selectedCode ? "11" : "8");
      c.setAttribute("fill", n.itemStyle.color);
      c.setAttribute("stroke", n.itemStyle.borderColor);
      c.setAttribute("stroke-width", "2");
      g.appendChild(c);

      const t = document.createElementNS(svgNS, "text");
      t.setAttribute("x", p.x + 12);
      t.setAttribute("y", p.y + 4);
      t.setAttribute("font-size", "11");
      t.setAttribute("fill", cssVar("--ink", ""));
      t.textContent = n.name;
      g.appendChild(t);

      svg.appendChild(g);
    });

    chartContainer.appendChild(svg);
  }

  function renderGraph() {
    const { nodes, links } = buildGraphData();
    if (typeof window.echarts === "undefined") {
      renderSvgFallback(nodes, links);
      return;
    }
    if (!chartInstance) {
      chartInstance = window.echarts.init(chartContainer);
      chartInstance.on("click", params => {
        if (params.dataType === "node" && params.data && params.data.id) {
          state.selectedCode = params.data.id;
          state.inspectorTab = "detail";
          syncTabButtons();
          renderAll();
        }
      });
      window.addEventListener("resize", () => chartInstance && chartInstance.resize());
    }
    chartInstance.setOption({
      tooltip: {
        trigger: "item",
        formatter: p => p.dataType === "node" ? (p.data.name + " (" + p.data.id + ")") : (p.data.value || "")
      },
      series: [{
        type: "graph",
        layout: "force",
        roam: true,
        draggable: true,
        data: nodes,
        links: links,
        edgeSymbol: ["none", "arrow"],
        edgeSymbolSize: [4, 7],
        label: { show: true, position: "right", fontSize: 11, color: cssVar("--ink", "") },
        lineStyle: { color: cssVar("--edge", ""), width: 1.3, curveness: 0.14 },
        force: { repulsion: 210, edgeLength: 95, gravity: 0.08 },
      }]
    }, true);
  }

  function syncTabButtons() {
    document.getElementById("tab-detail").setAttribute("aria-selected", state.inspectorTab === "detail" ? "true" : "false");
    document.getElementById("tab-sources").setAttribute("aria-selected", state.inspectorTab === "sources" ? "true" : "false");
    document.getElementById("tab-rules").setAttribute("aria-selected", state.inspectorTab === "rules" ? "true" : "false");
  }

  function syncSelectionToFiltered() {
    const list = filteredRows();
    if (!list.length) {
      state.selectedCode = null;
      return;
    }
    if (!state.selectedCode || !list.some(r => r.code === state.selectedCode)) {
      state.selectedCode = list[0].code;
    }
  }

  function renderAll() {
    renderCatalog();
    renderInspector();
    renderGraph();
  }

  function applyFilterChange() {
    syncSelectionToFiltered();
    renderAll();
  }

  searchInput.addEventListener("input", e => { state.search = e.target.value; applyFilterChange(); });
  moduleFilter.addEventListener("change", e => { state.module = e.target.value; applyFilterChange(); });
  kindFilter.addEventListener("change", e => { state.kind = e.target.value; applyFilterChange(); });
  toggleDep.addEventListener("change", e => { state.showDeprecated = e.target.checked; applyFilterChange(); });

  document.querySelectorAll("[data-graph-mode]").forEach(btn => {
    btn.addEventListener("click", () => {
      state.graphMode = btn.getAttribute("data-graph-mode");
      document.querySelectorAll("[data-graph-mode]").forEach(b => b.setAttribute("aria-pressed", b === btn ? "true" : "false"));
      renderGraph();
    });
  });

  document.getElementById("fit-btn").addEventListener("click", () => renderGraph());
  document.getElementById("clear-btn").addEventListener("click", () => {
    state.selectedCode = null;
    renderAll();
  });

  document.getElementById("tab-detail").addEventListener("click", () => { state.inspectorTab = "detail"; syncTabButtons(); renderInspector(); });
  document.getElementById("tab-sources").addEventListener("click", () => { state.inspectorTab = "sources"; syncTabButtons(); renderInspector(); });
  document.getElementById("tab-rules").addEventListener("click", () => { state.inspectorTab = "rules"; syncTabButtons(); renderInspector(); });

  syncSelectionToFiltered();
  renderAll();
})();"""
