"""Zero-external-dependency Offline Atlas Snapshot HTML compiler (ADR 0002)."""

from __future__ import annotations

import html
import json
from pathlib import Path

from workbench.meta_schema.converter import bundle_to_atlas_html_payload
from workbench.meta_schema.models import OntologyBundle

from workbench.meta_schema.html_template_assets import OFFLINE_ATLAS_CSS, OFFLINE_ATLAS_JS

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
{OFFLINE_ATLAS_CSS}
</style>
</head>
<body>
<header>
  <div class="brand">
    <div class="eyebrow">AI4S Ontology · 离线图谱快照</div>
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
{OFFLINE_ATLAS_JS}
</script>
</body>
</html>
"""
