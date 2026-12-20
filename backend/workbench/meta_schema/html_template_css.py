"""Static CSS asset for Offline Atlas HTML snapshots (split out of html_template_assets.py)."""

from __future__ import annotations

OFFLINE_ATLAS_CSS = r""":root {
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
  --line-hover: #d0d0ca;
  --edge: #c9ccd1;
  --edge-svg: #d5d7dc;
  --entity: #2f5d8a;
  --relation: #c2742f;
  --attribute: #7a6fa8;
  --parameter: #3f8f7f;
  --deprecated: #8c939e;
  --danger: #b4232c;
  --danger-soft: #fbeaea;
  --danger-border: #efcaca;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--bg-canvas);
  color: var(--ink);
  font: 14px/1.55 "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
}
header {
  padding: 14px 24px;
  border-bottom: 1px solid var(--line);
  background: var(--panel);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
}
.brand h1 {
  margin: 0 0 6px;
  font: 700 20px/1.3 "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
}
.eyebrow {
  font-size: 12px;
  color: var(--ink-muted);
  font-weight: 500;
  margin-bottom: 2px;
}
.meta-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 8px;
  border-radius: 6px;
  border: 1px solid var(--line);
  background: var(--bg-subtle);
  font-size: 12px;
  color: var(--ink-muted);
}
.pill strong { color: var(--ink); font-weight: 600; }
.stats {
  display: flex;
  gap: 18px;
  flex-wrap: wrap;
}
.stat {
  text-align: right;
}
.stat strong {
  display: block;
  font: 700 20px/1.2 "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
  color: var(--ink);
}
.stat span {
  font-size: 12px;
  color: var(--ink-muted);
}
.workspace {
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
}
@media (max-width: 1120px) {
  .workspace {
    grid-template-columns: 1fr;
    height: auto;
  }
  .card, .stage {
    border-right: 0 !important;
    border-bottom: 1px solid var(--line);
  }
}
.card {
  background: var(--panel);
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
  border-right: 1px solid var(--line);
}
.card:last-child {
  border-right: 0;
}
.catalog-head {
  padding: 12px 14px;
  border-bottom: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.catalog-head input, .catalog-head select {
  width: 100%;
  padding: 7px 10px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--panel);
  color: var(--ink);
  font: inherit;
}
.filter-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: var(--ink-muted);
}
.catalog-list {
  overflow: auto;
  flex: 1;
  padding: 6px 8px 12px;
}
.term-item {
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
}
.term-item:hover {
  background: var(--bg-subtle);
}
.term-item[aria-pressed="true"] {
  background: var(--accent-soft);
  border-color: var(--accent);
}
.term-item.is-deprecated {
  opacity: 0.65;
}
.dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  flex: none;
  background: var(--entity);
}
.dot.relation { border-radius: 2px; transform: rotate(45deg); background: var(--relation); }
.dot.attribute { border-radius: 2px; background: var(--attribute); }
.dot.parameter { border-radius: 50%; border: 2px solid var(--parameter); background: transparent; }
.dot.deprecated { background: var(--deprecated); border-color: var(--deprecated); }
.term-title {
  font-weight: 600;
  font-size: 13px;
  display: block;
}
.term-sub {
  font-size: 11px;
  color: var(--ink-muted);
  display: block;
  word-break: break-all;
  font-family: SFMono-Regular, Cascadia Code, Consolas, monospace;
}
.stage {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  min-height: 0;
  border-right: 1px solid var(--line);
  background: var(--panel);
}
.toolbar {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.btn {
  border: 1px solid var(--line);
  background: var(--panel);
  color: var(--ink);
  border-radius: 6px;
  padding: 6px 12px;
  min-height: 32px;
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}
.btn:hover {
  background: var(--bg-subtle);
  border-color: var(--line-hover);
}
.btn[aria-pressed="true"] {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent);
  font-weight: 600;
}
.graph-box {
  flex: 1;
  min-height: 440px;
  position: relative;
  border: 1px solid var(--line);
  border-radius: 8px;
  background-color: var(--bg-canvas);
}
#chart {
  width: 100%;
  height: 100%;
  min-height: 440px;
}
.legend {
  display: flex;
  gap: 14px;
  flex-wrap: wrap;
  font-size: 12px;
  color: var(--ink-muted);
  padding: 2px 4px;
}
.legend span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.inspector-tabs {
  display: flex;
  border-bottom: 1px solid var(--line);
  background: var(--panel);
}
.inspector-tabs button {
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
}
.inspector-tabs button[aria-selected="true"] {
  color: var(--accent);
  border-bottom-color: var(--accent);
  background: var(--panel);
}
.inspector-body {
  padding: 14px 16px;
  overflow: auto;
  flex: 1;
}
.section {
  margin-bottom: 14px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}
.section:last-child {
  border-bottom: 0;
}
.section-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-muted);
  margin-bottom: 6px;
}
.badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 11px;
  border: 1px solid var(--line);
  background: var(--bg-subtle);
  color: var(--ink-muted);
  margin-right: 6px;
  margin-bottom: 4px;
}
.badge.dep {
  background: var(--danger-soft);
  color: var(--danger);
  border-color: var(--danger-border);
}
.quote-card {
  border-left: 3px solid var(--accent);
  background: var(--bg-canvas);
  border-radius: 0 6px 6px 0;
  padding: 8px 10px;
  margin-bottom: 8px;
  font-size: 12px;
}
.quote-meta {
  font-size: 11px;
  color: var(--ink-muted);
  margin-bottom: 4px;
}
.rules-pre {
  white-space: pre-wrap;
  word-break: break-word;
  font-family: SFMono-Regular, Cascadia Code, Consolas, monospace;
  font-size: 12px;
  background: var(--bg-canvas);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 10px;
  margin: 0;
}"""
