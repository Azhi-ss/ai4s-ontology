"""Zero-external-dependency Offline Atlas Snapshot HTML compiler (ADR 0002)."""

from __future__ import annotations

import html
import json
from pathlib import Path

from workbench.meta_schema.converter import bundle_to_atlas_html_payload
from workbench.meta_schema.models import OntologyBundle


def _safe_json_for_script_tag(payload: object) -> str:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return raw.replace("</", "<\\/")


def compile_offline_atlas_html(
    bundle: OntologyBundle,
    echarts_js_path: Path | None = None,
    title_override: str | None = None,
) -> str:
    """Compile an OntologyBundle into a self-contained zero-external-link offline Atlas HTML."""
    payload = bundle_to_atlas_html_payload(bundle)
    payload_json = _safe_json_for_script_tag(payload)

    title_text = title_override or f"{bundle.domain_name} · 离线本体图谱快照 ({bundle.version})"
    escaped_title = html.escape(title_text, quote=True)
    escaped_domain = html.escape(bundle.domain_name, quote=True)
    escaped_version = html.escape(bundle.version, quote=True)
    escaped_sha = html.escape(bundle.sha256[:16], quote=True)
    escaped_full_sha = html.escape(bundle.sha256, quote=True)

    echarts_script_block = ""
    if echarts_js_path is not None and echarts_js_path.is_file():
        echarts_src = echarts_js_path.read_text(encoding="utf-8")
        if "</script" in echarts_src.lower():
            echarts_src = echarts_src.replace("</script", "<\\/script").replace("</SCRIPT", "<\\/SCRIPT")
        echarts_script_block = f"<script>\n{echarts_src}\n</script>"

    counts = payload["counts"]

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escaped_title}</title>
<style>
:root {{
  --bg-canvas: #f7f7f5;
  --paper-soft: #f7f7f5;
  --panel: #ffffff;
  --bg-subtle: #f3f4f6;
  --ink: #1f2328;
  --ink-muted: #5c6370;
  --accent: #2f5d8a;
  --accent-hover: #264d73;
  --accent-soft: #eaf0f6;
  --plum: #2f5d8a;
  --plum-soft: #eaf0f6;
  --amber: #5c6370;
  --line: #e5e5e0;
  --entity: #2f5d8a;
  --relation: #c2742f;
  --attribute: #7a6fa8;
  --parameter: #3f8f7f;
  --deprecated: #8c939e;
  --danger: #b4232c;
  --danger-soft: #fbeaea;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  background: var(--bg-canvas);
  color: var(--ink);
  font: 14px/1.55 "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
}}
header {{
  padding: 14px 24px;
  border-bottom: 1px solid var(--line);
  background: var(--panel);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
}}
.brand h1 {{
  margin: 0 0 6px;
  font: 700 20px/1.3 "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
}}
.eyebrow {{
  font-size: 12px;
  color: var(--ink-muted);
  font-weight: 500;
  margin-bottom: 2px;
}}
.meta-pills {{
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}}
.pill {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 8px;
  border-radius: 6px;
  border: 1px solid var(--line);
  background: var(--bg-subtle);
  font-size: 12px;
  color: var(--ink-muted);
}}
.pill strong {{ color: var(--ink); font-weight: 600; }}
.stats {{
  display: flex;
  gap: 18px;
  flex-wrap: wrap;
}}
.stat {{
  text-align: right;
}}
.stat strong {{
  display: block;
  font: 700 20px/1.2 "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
  color: var(--ink);
}}
.stat span {{
  font-size: 12px;
  color: var(--ink-muted);
}}
.workspace {{
  display: grid;
  grid-template-columns: 280px minmax(360px, 1fr) 360px;
  gap: 0;
  margin: 14px 18px;
  height: calc(100vh - 108px);
  min-height: 580px;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 12px;
  overflow: hidden;
  box-shadow: 0 1px 2px rgba(0, 0, 0, .04);
}}
@media (max-width: 1120px) {{
  .workspace {{
    grid-template-columns: 1fr;
    height: auto;
  }}
  .card, .stage {{
    border-right: 0 !important;
    border-bottom: 1px solid var(--line);
  }}
}}
.card {{
  background: var(--panel);
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
  border-right: 1px solid var(--line);
}}
.card:last-child {{
  border-right: 0;
}}
.catalog-head {{
  padding: 12px 14px;
  border-bottom: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  gap: 8px;
}}
.catalog-head input, .catalog-head select {{
  width: 100%;
  padding: 7px 10px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--panel);
  color: var(--ink);
  font: inherit;
}}
.filter-row {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: var(--ink-muted);
}}
.catalog-list {{
  overflow: auto;
  flex: 1;
  padding: 6px 8px 12px;
}}
.term-item {{
  width: 100%;
  border: 1px solid transparent;
  background: transparent;
  border-radius: 6px;
  text-align: left;
  padding: 7px 10px;
  margin-bottom: 2px;
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--ink);
  font: inherit;
}}
.term-item:hover {{
  background: var(--bg-subtle);
}}
.term-item[aria-pressed="true"] {{
  background: var(--accent-soft);
  border-color: var(--accent);
}}
.term-item.is-deprecated {{
  opacity: 0.65;
}}
.dot {{
  width: 9px;
  height: 9px;
  border-radius: 50%;
  flex: none;
  background: var(--entity);
}}
.dot.relation {{ border-radius: 2px; transform: rotate(45deg); background: var(--relation); }}
.dot.attribute {{ border-radius: 2px; background: var(--attribute); }}
.dot.parameter {{ border-radius: 50%; border: 2px solid var(--parameter); background: transparent; }}
.dot.deprecated {{ background: var(--deprecated); border-color: var(--deprecated); }}
.term-title {{
  font-weight: 600;
  font-size: 13px;
  display: block;
}}
.term-sub {{
  font-size: 11px;
  color: var(--ink-muted);
  display: block;
  word-break: break-all;
  font-family: SFMono-Regular, Cascadia Code, Consolas, monospace;
}}
.stage {{
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  min-height: 0;
  border-right: 1px solid var(--line);
  background: var(--panel);
}}
.toolbar {{
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}}
.btn {{
  border: 1px solid var(--line);
  background: var(--panel);
  color: var(--ink);
  border-radius: 6px;
  padding: 6px 12px;
  min-height: 32px;
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}}
.btn:hover {{
  background: var(--bg-subtle);
  border-color: #d0d0ca;
}}
.btn[aria-pressed="true"] {{
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent);
  font-weight: 600;
}}
.graph-box {{
  flex: 1;
  min-height: 440px;
  position: relative;
  border: 1px solid var(--line);
  border-radius: 8px;
  background-color: var(--bg-canvas);
}}
#chart {{
  width: 100%;
  height: 100%;
  min-height: 440px;
}}
.legend {{
  display: flex;
  gap: 14px;
  flex-wrap: wrap;
  font-size: 12px;
  color: var(--ink-muted);
  padding: 2px 4px;
}}
.legend span {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
}}
.inspector-tabs {{
  display: flex;
  border-bottom: 1px solid var(--line);
  background: var(--panel);
}}
.inspector-tabs button {{
  flex: 1;
  border: 0;
  border-bottom: 2px solid transparent;
  background: transparent;
  padding: 10px 8px;
  font: inherit;
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-muted);
  cursor: pointer;
}}
.inspector-tabs button[aria-selected="true"] {{
  color: var(--accent);
  border-bottom-color: var(--accent);
  background: var(--panel);
}}
.inspector-body {{
  padding: 14px 16px;
  overflow: auto;
  flex: 1;
}}
.section {{
  margin-bottom: 14px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}}
.section:last-child {{
  border-bottom: 0;
}}
.section-label {{
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-muted);
  margin-bottom: 6px;
}}
.badge {{
  display: inline-block;
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 11px;
  border: 1px solid var(--line);
  background: var(--bg-subtle);
  color: var(--ink-muted);
  margin-right: 6px;
  margin-bottom: 4px;
}}
.badge.dep {{
  background: var(--danger-soft);
  color: var(--danger);
  border-color: #efcaca;
}}
.quote-card {{
  border-left: 3px solid var(--accent);
  background: var(--bg-canvas);
  border-radius: 0 6px 6px 0;
  padding: 8px 10px;
  margin-bottom: 8px;
  font-size: 12px;
}}
.quote-meta {{
  font-size: 11px;
  color: var(--ink-muted);
  margin-bottom: 4px;
}}
.rules-pre {{
  white-space: pre-wrap;
  word-break: break-word;
  font-family: SFMono-Regular, Cascadia Code, Consolas, monospace;
  font-size: 12px;
  background: var(--bg-canvas);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 10px;
  margin: 0;
}}
</style>
</head>
<body>
<header>
  <div class="brand">
    <div class="eyebrow">行业本体工作台 · 离线图谱快照</div>
    <h1>{escaped_domain}</h1>
    <div class="meta-pills">
      <span class="pill">版本 <strong>{escaped_version}</strong></span>
      <span class="pill" title="{escaped_full_sha}">SHA-256 <strong>{escaped_sha}</strong></span>
      <span class="pill">完全离线 · 零外部请求</span>
    </div>
  </div>
  <div class="stats">
    <div class="stat"><strong>{counts["entity"]}</strong><span>实体</span></div>
    <div class="stat"><strong>{counts["relation"]}</strong><span>关系</span></div>
    <div class="stat"><strong>{counts["attribute"]}</strong><span>属性</span></div>
    <div class="stat"><strong>{counts["parameter"]}</strong><span>指标</span></div>
  </div>
</header>

<main class="workspace">
  <aside class="card" aria-label="概念目录">
    <div class="catalog-head">
      <input id="search-input" type="search" placeholder="搜索编码、中文名、定义、模块...">
      <select id="module-filter" aria-label="按模块筛选">
        <option value="">全部模块</option>
      </select>
      <select id="kind-filter" aria-label="按类型筛选">
        <option value="">全部类型 (实体/关系/属性/指标)</option>
        <option value="entity">实体类型</option>
        <option value="relation">关系类型</option>
        <option value="attribute">数据属性</option>
        <option value="parameter">指标目录</option>
      </select>
      <div class="filter-row">
        <label><input id="toggle-deprecated" type="checkbox"> 显示已废弃词项</label>
        <span id="match-count"></span>
      </div>
    </div>
    <div id="catalog-list" class="catalog-list"></div>
  </aside>

  <section class="stage">
    <div class="toolbar">
      <button class="btn" data-graph-mode="all" aria-pressed="true">全景网络</button>
      <button class="btn" data-graph-mode="inheritance" aria-pressed="false">继承层级</button>
      <button class="btn" data-graph-mode="relations" aria-pressed="false">关系拓扑</button>
      <button class="btn" id="fit-btn">适应画布</button>
      <button class="btn" id="clear-btn">清除选中</button>
    </div>
    <div class="graph-box">
      <div id="chart" role="img" aria-label="交互本体关系图"></div>
    </div>
    <div class="legend">
      <span><i class="dot"></i>实体</span>
      <span><i class="dot relation"></i>关系</span>
      <span><i class="dot attribute"></i>属性</span>
      <span><i class="dot parameter"></i>指标</span>
      <span><i class="dot deprecated"></i>已废弃</span>
    </div>
  </section>

  <aside class="card" aria-label="详情与规则台账">
    <div class="inspector-tabs">
      <button id="tab-detail" aria-selected="true">词项详情</button>
      <button id="tab-sources" aria-selected="false">来源台账</button>
      <button id="tab-rules" aria-selected="false">领域规则</button>
    </div>
    <div id="inspector-body" class="inspector-body"></div>
  </aside>
</main>

<script id="ontology-data" type="application/json">{payload_json}</script>
{echarts_script_block}
<script>
(function() {{
  const rawEl = document.getElementById("ontology-data");
  const DATA = JSON.parse(rawEl ? rawEl.textContent : "{{}}");
  const rows = Array.isArray(DATA.rows) ? DATA.rows : [];
  const sources = Array.isArray(DATA.sources) ? DATA.sources : [];
  const byCode = Object.create(null);
  rows.forEach(r => {{ byCode[r.code] = r; }});
  const sourceById = Object.create(null);
  sources.forEach(s => {{ sourceById[s.id] = s; }});

  const state = {{
    search: "",
    module: "",
    kind: "",
    showDeprecated: false,
    graphMode: "all",
    selectedCode: rows.length ? rows[0].code : null,
    inspectorTab: "detail",
  }};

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
  modules.forEach(mod => {{
    const opt = document.createElement("option");
    opt.value = mod;
    opt.textContent = mod;
    moduleFilter.appendChild(opt);
  }});

  function isDeprecated(row) {{
    return row && row.lifecycle_status === "deprecated";
  }}

  function filteredRows() {{
    const q = state.search.trim().toLowerCase();
    return rows.filter(r => {{
      if (!state.showDeprecated && isDeprecated(r)) return false;
      if (state.module && r.module !== state.module) return false;
      if (state.kind && r.kind !== state.kind) return false;
      if (!q) return true;
      const hay = [r.code, r.label, r.project_definition, r.module, r.why_needed].join(" ").toLowerCase();
      return hay.includes(q);
    }});
  }}

  function renderCatalog() {{
    const list = filteredRows();
    matchCountEl.textContent = list.length + " 项";
    catalogListEl.textContent = "";
    list.forEach(r => {{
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

      btn.addEventListener("click", () => {{
        state.selectedCode = r.code;
        state.inspectorTab = "detail";
        syncTabButtons();
        renderAll();
      }});
      catalogListEl.appendChild(btn);
    }});
  }}

  function addSection(parent, labelText, buildFn) {{
    const sec = document.createElement("div");
    sec.className = "section";
    const lbl = document.createElement("div");
    lbl.className = "section-label";
    lbl.textContent = labelText;
    sec.appendChild(lbl);
    buildFn(sec);
    parent.appendChild(sec);
  }}

  function renderInspector() {{
    inspectorBodyEl.textContent = "";
    if (state.inspectorTab === "sources") {{
      addSection(inspectorBodyEl, "来源台账 (" + sources.length + ")", sec => {{
        if (!sources.length) {{
          const p = document.createElement("p");
          p.textContent = "当前版本暂无登记来源。";
          sec.appendChild(p);
          return;
        }}
        sources.forEach(s => {{
          const card = document.createElement("div");
          card.className = "quote-card";
          const meta = document.createElement("div");
          meta.className = "quote-meta";
          meta.textContent = "[" + s.id + "] " + (s.kind || "") + (s.doi ? " · DOI: " + s.doi : "");
          const title = document.createElement("div");
          title.textContent = s.name || s.id;
          card.appendChild(meta);
          card.appendChild(title);
          if (s.reading_status) {{
            const rs = document.createElement("div");
            rs.className = "quote-meta";
            rs.textContent = s.reading_status;
            card.appendChild(rs);
          }}
          sec.appendChild(card);
        }});
      }});
      return;
    }}

    if (state.inspectorTab === "rules") {{
      addSection(inspectorBodyEl, "领域抽取与建模规则", sec => {{
        const pre = document.createElement("pre");
        pre.className = "rules-pre";
        pre.textContent = DATA.domain_rules || "（无 domain-rules.txt）";
        sec.appendChild(pre);
      }});
      return;
    }}

    const term = state.selectedCode ? byCode[state.selectedCode] : null;
    if (!term) {{
      const p = document.createElement("p");
      p.textContent = "请在左侧目录或中间图谱中选择一个本体词项。";
      inspectorBodyEl.appendChild(p);
      return;
    }}

    addSection(inspectorBodyEl, "基本信息", sec => {{
      const h = document.createElement("h3");
      h.style.margin = "0 0 6px";
      h.textContent = (term.label || term.code) + " (" + term.code + ")";
      sec.appendChild(h);

      const badges = document.createElement("div");
      const kindBadge = document.createElement("span");
      kindBadge.className = "badge";
      kindBadge.textContent = term.kind;
      badges.appendChild(kindBadge);

      if (term.module) {{
        const modBadge = document.createElement("span");
        modBadge.className = "badge";
        modBadge.textContent = term.module;
        badges.appendChild(modBadge);
      }}
      if (isDeprecated(term)) {{
        const depBadge = document.createElement("span");
        depBadge.className = "badge dep";
        depBadge.textContent = "已废弃" + (term.replaced_by ? " → " + term.replaced_by : "");
        badges.appendChild(depBadge);
      }}
      sec.appendChild(badges);

      if (term.iri) {{
        const iriEl = document.createElement("div");
        iriEl.className = "term-sub";
        iriEl.textContent = "IRI: " + term.iri;
        sec.appendChild(iriEl);
      }}
      if (term.status || term.adoption_status) {{
        const stEl = document.createElement("div");
        stEl.className = "term-sub";
        stEl.textContent = "采纳状态: " + (term.adoption_status || term.status);
        sec.appendChild(stEl);
      }}
    }});

    addSection(inspectorBodyEl, "定义与建模依据", sec => {{
      const def = document.createElement("p");
      def.style.margin = "0 0 8px";
      def.textContent = term.project_definition || "（无定义）";
      sec.appendChild(def);
      if (term.why_needed) {{
        const why = document.createElement("p");
        why.style.margin = "0";
        why.style.color = "var(--ink-muted)";
        why.style.fontSize = "12px";
        why.textContent = "建模理由: " + term.why_needed;
        sec.appendChild(why);
      }}
    }});

    addSection(inspectorBodyEl, "结构约束", sec => {{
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
    }});

    addSection(inspectorBodyEl, "证据引句 (" + (term.evidence ? term.evidence.length : 0) + ")", sec => {{
      if (term.source_note) {{
        const sn = document.createElement("div");
        sn.className = "term-sub";
        sn.style.marginBottom = "8px";
        sn.textContent = "来源出处摘记: " + term.source_note;
        sec.appendChild(sn);
      }}
      const evs = Array.isArray(term.evidence) ? term.evidence : [];
      if (!evs.length) {{
        const empty = document.createElement("div");
        empty.className = "term-sub";
        empty.textContent = "暂无结构化引句。";
        sec.appendChild(empty);
        return;
      }}
      evs.forEach(ev => {{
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
        if (reasonText) {{
          const reasonEl = document.createElement("div");
          reasonEl.className = "quote-meta";
          reasonEl.textContent = "角色与建模理由：" + reasonText;
          card.appendChild(reasonEl);
        }}
        sec.appendChild(card);
      }});
    }});
  }}

  function buildGraphData() {{
    const visible = filteredRows();
    const visibleSet = new Set(visible.map(r => r.code));
    const colorMap = {{
      entity: "#2f5d8a",
      relation: "#c2742f",
      attribute: "#7a6fa8",
      parameter: "#3f8f7f",
    }};

    const nodes = [];
    const links = [];

    visible.forEach(r => {{
      if (state.graphMode === "inheritance" && r.kind !== "entity") return;
      if (state.graphMode === "relations" && r.kind !== "entity" && r.kind !== "relation") return;
      const isSelected = r.code === state.selectedCode;
      nodes.push({{
        id: r.code,
        name: r.label || r.code,
        value: r.kind,
        symbolSize: isSelected ? 26 : (r.kind === "entity" ? 18 : 13),
        itemStyle: {{
          color: isDeprecated(r) ? "#8c939e" : (colorMap[r.kind] || "#2f5d8a"),
          borderColor: isSelected ? "#1f2328" : "#ffffff",
          borderWidth: isSelected ? 2.5 : 1.5,
        }},
      }});
    }});

    const nodeIds = new Set(nodes.map(n => n.id));

    visible.forEach(r => {{
      if (r.kind === "entity" && r.local_parent && nodeIds.has(r.code) && nodeIds.has(r.local_parent)) {{
        if (state.graphMode !== "relations") {{
          links.push({{ source: r.code, target: r.local_parent, value: "subClassOf" }});
        }}
      }}
      if (r.kind === "relation" && state.graphMode !== "inheritance") {{
        (r.allowed_source_classes || []).forEach(s => {{
          if (nodeIds.has(s) && nodeIds.has(r.code)) links.push({{ source: s, target: r.code, value: "source" }});
        }});
        (r.allowed_target_classes || []).forEach(t => {{
          if (nodeIds.has(t) && nodeIds.has(r.code)) links.push({{ source: r.code, target: t, value: "target" }});
        }});
      }}
      if ((r.kind === "attribute" || r.kind === "parameter") && state.graphMode === "all") {{
        (r.owner_classes || []).forEach(o => {{
          if (nodeIds.has(o) && nodeIds.has(r.code)) links.push({{ source: o, target: r.code, value: r.kind }});
        }});
      }}
    }});

    return {{ nodes, links }};
  }}

  let chartInstance = null;

  function renderSvgFallback(nodes, links) {{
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
    nodes.forEach((n, idx) => {{
      const angle = (2 * Math.PI * idx) / Math.max(nodes.length, 1);
      pos[n.id] = {{
        x: cx + radius * Math.cos(angle),
        y: cy + radius * Math.sin(angle),
      }};
    }});

    links.forEach(l => {{
      const a = pos[l.source];
      const b = pos[l.target];
      if (!a || !b) return;
      const line = document.createElementNS(svgNS, "line");
      line.setAttribute("x1", a.x);
      line.setAttribute("y1", a.y);
      line.setAttribute("x2", b.x);
      line.setAttribute("y2", b.y);
      line.setAttribute("stroke", "#d5d7dc");
      line.setAttribute("stroke-width", "1.2");
      svg.appendChild(line);
    }});

    nodes.forEach(n => {{
      const p = pos[n.id];
      const g = document.createElementNS(svgNS, "g");
      g.style.cursor = "pointer";
      g.addEventListener("click", () => {{
        state.selectedCode = n.id;
        state.inspectorTab = "detail";
        syncTabButtons();
        renderAll();
      }});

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
      t.setAttribute("fill", "#1f2328");
      t.textContent = n.name;
      g.appendChild(t);

      svg.appendChild(g);
    }});

    chartContainer.appendChild(svg);
  }}

  function renderGraph() {{
    const {{ nodes, links }} = buildGraphData();
    if (typeof window.echarts === "undefined") {{
      renderSvgFallback(nodes, links);
      return;
    }}
    if (!chartInstance) {{
      chartInstance = window.echarts.init(chartContainer);
      chartInstance.on("click", params => {{
        if (params.dataType === "node" && params.data && params.data.id) {{
          state.selectedCode = params.data.id;
          state.inspectorTab = "detail";
          syncTabButtons();
          renderAll();
        }}
      }});
      window.addEventListener("resize", () => chartInstance && chartInstance.resize());
    }}
    chartInstance.setOption({{
      tooltip: {{
        trigger: "item",
        formatter: p => p.dataType === "node" ? (p.data.name + " (" + p.data.id + ")") : (p.data.value || "")
      }},
      series: [{{
        type: "graph",
        layout: "force",
        roam: true,
        draggable: true,
        data: nodes,
        links: links,
        edgeSymbol: ["none", "arrow"],
        edgeSymbolSize: [4, 7],
        label: {{ show: true, position: "right", fontSize: 11, color: "#1f2328" }},
        lineStyle: {{ color: "#c9ccd1", width: 1.3, curveness: 0.14 }},
        force: {{ repulsion: 210, edgeLength: 95, gravity: 0.08 }},
      }}]
    }}, true);
  }}

  function syncTabButtons() {{
    document.getElementById("tab-detail").setAttribute("aria-selected", state.inspectorTab === "detail" ? "true" : "false");
    document.getElementById("tab-sources").setAttribute("aria-selected", state.inspectorTab === "sources" ? "true" : "false");
    document.getElementById("tab-rules").setAttribute("aria-selected", state.inspectorTab === "rules" ? "true" : "false");
  }}

  function renderAll() {{
    renderCatalog();
    renderInspector();
    renderGraph();
  }}

  searchInput.addEventListener("input", e => {{ state.search = e.target.value; renderAll(); }});
  moduleFilter.addEventListener("change", e => {{ state.module = e.target.value; renderAll(); }});
  kindFilter.addEventListener("change", e => {{ state.kind = e.target.value; renderAll(); }});
  toggleDep.addEventListener("change", e => {{ state.showDeprecated = e.target.checked; renderAll(); }});

  document.querySelectorAll("[data-graph-mode]").forEach(btn => {{
    btn.addEventListener("click", () => {{
      state.graphMode = btn.getAttribute("data-graph-mode");
      document.querySelectorAll("[data-graph-mode]").forEach(b => b.setAttribute("aria-pressed", b === btn ? "true" : "false"));
      renderGraph();
    }});
  }});

  document.getElementById("fit-btn").addEventListener("click", () => renderGraph());
  document.getElementById("clear-btn").addEventListener("click", () => {{
    state.selectedCode = null;
    renderAll();
  }});

  document.getElementById("tab-detail").addEventListener("click", () => {{ state.inspectorTab = "detail"; syncTabButtons(); renderInspector(); }});
  document.getElementById("tab-sources").addEventListener("click", () => {{ state.inspectorTab = "sources"; syncTabButtons(); renderInspector(); }});
  document.getElementById("tab-rules").addEventListener("click", () => {{ state.inspectorTab = "rules"; syncTabButtons(); renderInspector(); }});

  renderAll();
}})();
</script>
</body>
</html>
"""
