"""Sanitized user-friendly QA retrieval trace extractor and workspace prompt builder."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Literal
from urllib.parse import urlparse

from workbench.meta_schema.atlas_v1 import module_label, normalize_module_id
from workbench.qa_engine.module_guard import build_module_lock_prompt_rules
from workbench.qa_engine.trace_title_resolver import (
    build_source_title_map,
    format_native_tool_trace_step,
    resolve_library_hit_titles,
)

TraceStepKind = Literal["馆藏目录", "馆藏检索", "原文精读", "联网检索", "数据分析"]

_HEREDOC_BLOCK_RE = re.compile(
    r"<<-?\s*['\"]?([A-Za-z0-9_]+)['\"]?.*?(?:\n\1\b|\Z)",
    re.DOTALL,
)
_PARSED_MD_ID_RE = re.compile(r"(?:parsed|raw/[A-Za-z0-9_-]+)/([A-Za-z0-9_.-]+)\.(?:md|pdf|xml)\b")
_JSON_SOURCE_ID_RE = re.compile(r'"source_id"\s*:\s*"([A-Za-z0-9_.-]+)"')
_KV_SOURCE_ID_RE = re.compile(r"\bsource_id=([A-Za-z0-9_.-]+)")
_QA_SEARCH_QUERY_RE = re.compile(
    r"""qa_search\.py\s+search\s+(?:"([^"]+)"|'([^']+)'|([^\s"'-][^\s"']*))"""
)
_QA_FETCH_URL_RE = re.compile(
    r"""qa_search\.py\s+fetch\s+(?:"([^"]+)"|'([^']+)'|(\S+))"""
)
_WRITES_CITATIONS_RE = re.compile(
    r"""(?:>\s*(?:\./)?citations\.json\b|['"](?:\./)?citations\.json['"]\s*,\s*['"]w['"]|Path\(['"](?:\./)?citations\.json['"]\)\.write_text)"""
)
_IGNORED_SOURCE_IDS = frozenset({"S0", "CATALOG", "NOTES", "PROMPT", "README"})


def sanitize_command_summary(
    command: str,
    *,
    data_dir: Path | None = None,
    repo_root: Path | None = None,
    session_dir: Path | None = None,
    max_chars: int = 110,
) -> str:
    """Strip heredocs, absolute filesystem prefixes, and tmp dirs into a readable 1-line summary."""
    text = _HEREDOC_BLOCK_RE.sub("", command or "").strip()
    for p, repl in (
        (session_dir, "."),
        (data_dir, "$ONTOLOGY_DATA_DIR"),
        (repo_root, "."),
    ):
        if p is not None:
            for cand in (str(p.resolve()), str(p)):
                if cand:
                    text = text.replace(cand, repl)

    text = re.sub(r"\$\{?ONTOLOGY_DATA_DIR\}?/domains/", "domains/", text)
    text = re.sub(r"/(?:Users|home|var|private|tmp)/[^\s\"']*?/domains/", "domains/", text)
    text = re.sub(r"(?:/private)?/var/folders/[^\s\"':;]+", "$TMPDIR", text)
    text = re.sub(r"/tmp/[^\s\"':;]+", "$TMPDIR", text)
    text = re.sub(r"/(?:Users|home)/[^\s\"':;]+", "<workspace>", text)
    text = " ".join(text.split())
    if len(text) > max_chars:
        return text[: max_chars - 1].rstrip() + "…"
    return text


def _extract_library_hits(command: str, output: str = "") -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for blob in (command or "", output or ""):
        for match in _PARSED_MD_ID_RE.finditer(blob):
            sid = match.group(1).strip()
            if not sid or sid.upper() in _IGNORED_SOURCE_IDS or "*" in sid:
                continue
            if sid not in seen:
                seen.add(sid)
                found.append(sid)
        for match in _JSON_SOURCE_ID_RE.finditer(blob):
            sid = match.group(1).strip()
            if not sid or sid.upper() in _IGNORED_SOURCE_IDS:
                continue
            if sid not in seen:
                seen.add(sid)
                found.append(sid)
        for match in _KV_SOURCE_ID_RE.finditer(blob):
            sid = match.group(1).strip()
            if not sid or sid.upper() in _IGNORED_SOURCE_IDS:
                continue
            if sid not in seen:
                seen.add(sid)
                found.append(sid)
    return found[:12]


def _extract_web_query(command: str) -> tuple[str | None, bool]:
    """Return `(query_or_url_summary, is_fetch)` if command invokes `qa_search.py`."""
    m_search = _QA_SEARCH_QUERY_RE.search(command or "")
    if m_search:
        q = (m_search.group(1) or m_search.group(2) or m_search.group(3) or "").strip()
        return (q or None), False
    m_fetch = _QA_FETCH_URL_RE.search(command or "")
    if m_fetch:
        raw_url = (m_fetch.group(1) or m_fetch.group(2) or m_fetch.group(3) or "").strip()
        if raw_url:
            parsed = urlparse(raw_url)
            host = parsed.netloc or raw_url
            tail = (parsed.path or "").rstrip("/")
            short = f"{host}{tail[:36]}" if parsed.netloc else raw_url[:56]
            return short, True
    return None, False


def classify_bash_step(command: str) -> TraceStepKind:
    """Classify a FreeHand `bash` command into one of 5 user-facing archival trace categories."""
    cmd = (command or "").strip()
    if "qa_search.py" in cmd:
        return "联网检索"

    has_catalog = "CATALOG.md" in cmd
    has_parsed = ("parsed/" in cmd) or bool(re.search(r"(?<!CATALOG)\.md\b", cmd))
    has_cli_query = "workbench.cli" in cmd and "query" in cmd

    if has_catalog and not has_parsed and not has_cli_query and not _WRITES_CITATIONS_RE.search(cmd):
        return "馆藏目录"

    if has_cli_query or re.search(r"\b(?:rg|grep|egrep|fgrep|find)\b", cmd) or "parsed/*.md" in cmd:
        return "馆藏检索"

    if "parsed/" in cmd or re.search(r"\b(?:sed|awk|head|tail)\b.*\.md\b", cmd):
        return "原文精读"

    return "数据分析"


def extract_trace_step(
    *,
    step: int,
    command: str,
    description: str = "",
    output: str = "",
    duration_ms: int = 0,
    data_dir: Path | None = None,
    repo_root: Path | None = None,
    session_dir: Path | None = None,
    tool_name: str = "bash",
    tool_args: dict[str, Any] | None = None,
    scopes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a sanitized, persistable `trace_steps` item for SSE streaming and `.ui_messages.json`."""
    domain_ids = [
        str(s.get("domain_id") or "").strip()
        for s in (scopes or [])
        if isinstance(s, dict) and str(s.get("domain_id") or "").strip()
    ]
    title_map = build_source_title_map(data_dir, domain_ids or None)

    native_step = format_native_tool_trace_step(
        step=step,
        tool_name=tool_name,
        tool_args=tool_args,
        output=output,
        duration_ms=duration_ms,
        title_map=title_map,
    )
    if native_step is not None:
        return native_step

    kind = classify_bash_step(command)
    web_query, is_fetch = _extract_web_query(command)
    library_hits = [] if kind == "馆藏目录" else _extract_library_hits(command, output)
    clean_cmd = sanitize_command_summary(
        command,
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=session_dir,
    )
    clean_desc = sanitize_command_summary(
        description or "",
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=session_dir,
    )

    if kind == "联网检索" and web_query:
        verb = "抓取外部文献页面" if is_fetch else "检索外部学术与技术文献"
        summary = f"{verb}：{web_query}"
    elif _WRITES_CITATIONS_RE.search(command or "") and kind == "数据分析":
        summary = "整理并核验本轮引文出处台账 (citations.json)"
    elif kind == "馆藏目录" and ("&&" not in clean_cmd and ";" not in clean_cmd):
        summary = clean_desc or "查阅领域文献目录"
    elif clean_desc and (clean_cmd.startswith("python3 -") or len(clean_cmd) > 84):
        summary = clean_desc
    else:
        summary = clean_cmd or clean_desc or "核查领域文献与数据"

    record: dict[str, Any] = {
        "step": int(max(1, step)),
        "kind": kind,
        "command_summary": summary,
        "duration_ms": int(max(0, duration_ms)),
        "library_hits": library_hits,
    }
    if library_hits and title_map:
        record["library_hit_titles"] = resolve_library_hit_titles(library_hits, title_map)
    if web_query:
        record["web_query"] = web_query
    return record


def build_trace_steps_from_tools(
    tools: list[dict[str, Any]],
    *,
    data_dir: Path | None = None,
    repo_root: Path | None = None,
    session_dir: Path | None = None,
    scopes: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Synthesize `trace_steps` for legacy persisted messages that only stored raw `tools`."""
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(tools or [], start=1):
        if not isinstance(item, dict):
            continue
        out.append(
            extract_trace_step(
                step=idx,
                command=str(item.get("command") or ""),
                description=str(item.get("description") or ""),
                output=str(item.get("output") or ""),
                duration_ms=int(item.get("duration_ms") or 0),
                data_dir=data_dir,
                repo_root=repo_root,
                session_dir=session_dir,
                tool_name=str(item.get("tool") or "bash"),
                tool_args=item.get("args") if isinstance(item.get("args"), dict) else None,
                scopes=scopes,
            )
        )
    return out


def build_scopes_context_block(
    scopes: list[dict[str, str]],
    *,
    web_search_enabled: bool = True,
) -> str:
    """First-message `<context>` block for pure domain-knowledge FreeHand QA + Split Research Canvas."""
    norm: list[dict[str, str]] = []
    for s in scopes:
        did = str(s.get("domain_id") or "").strip()
        if not did:
            continue
        ver = str(s.get("version") or "").strip()
        mid = normalize_module_id(s.get("module_id")) or ""
        dname = str(s.get("display_name") or s.get("domain_name") or did).strip()
        item: dict[str, str] = {"domain_id": did, "version": ver, "display_name": dname}
        if mid:
            item["module_id"] = mid
        norm.append(item)
    if not norm:
        return ""

    scope_lines = "\n".join(
        (
            f"- {s['display_name']} · {s['module_id']} {module_label(s['module_id'])} "
            f"(domain={s['domain_id']}, version={s['version']}, module={s['module_id']})"
            if s.get("module_id")
            else f"- {s['display_name']} (domain={s['domain_id']}, version={s['version']})"
        )
        for s in norm
    )
    module_rules = build_module_lock_prompt_rules(norm, web_search_enabled=web_search_enabled)
    if web_search_enabled:
        web_rule = (
            "2. 联网补充（本轮已开启）：馆藏优先！仅当馆藏 `parsed/*.md` 未覆盖所问内容或缺少关键技术细节时，\n"
            "   调用 `python3 qa_search.py search \"<关键词>\"`（必要时 `python3 qa_search.py fetch \"<url>\"`）补充检索开放学术论文与专业技术网页。"
        )
    else:
        web_rule = (
            "2. 联网补充（本轮已关闭）：100% 离线严守馆藏！本轮禁止调用 `qa_search.py`；\n"
            "   馆藏文献未涉及的部分请如实说明「当前所选领域的入库文献未涉及该内容」，绝不凭记忆编造数值或出处。\n"
            "   （若后续轮次用户开启联网补充，届时可用 `python3 qa_search.py search \"<关键词>\"` 与 `python3 qa_search.py fetch \"<url>\"`。）"
        )

    return (
        "<context>\n"
        "<workspace_context>\n"
        "角色定位：\n"
        "- 你是面向行业工程师与科研人员的【纯领域知识问答助手】，用自然、严谨的专业中文直接解释工艺流程、材料机理、设备条件与技术指标本身。\n"
        "领域回答红线：\n"
        "- 严禁谈论“本体如何建模”，严禁提及 TBox/ABox、父类/子类/模块归属、建模规则编号或生成本体草稿文件。\n"
        "- 严禁在正文或图块中输出任何英文驼峰类/关系编码（如 MaterialBatch）或 `[名称 · Code]`、`[Code @ ver]` 标签。\n"
        "- 严禁凭模型记忆编造无出处的具体数值、标准号或假链接。\n"
        "已锁定领域知识库范围（未选领域已被系统沙箱隔离阻断）：\n"
        f"{scope_lines}\n"
        f"{module_rules}"
        "工作区只读索引与私有目录（单一 bash 工具）：\n"
        "- `./CATALOG.md`（只读）：所选领域已入库馆藏文献表（含 `$ONTOLOGY_DATA_DIR/domains/<id>/parsed/*.md` 路径）与业务术语页码线索。\n"
        "- `./qa_search.py`（只读）：受控联网补充脚本（仅在当轮开启联网补充时可用：`search \"<关键词>\"` / `fetch \"<url>\"`）。\n"
        "- `$TMPDIR`（可写私有临时目录）：禁止写 `/tmp`；如需写临时脚本或中间文件，请写入 `$TMPDIR`。\n"
        "检索执行顺序（硬上限 12 轮，目标在 3～5 轮内完成检索、精选 3～6 条最核心出处，正文精炼在 800～1400 字）：\n"
        "1. 第 1 步先读 `./CATALOG.md` 选定 2～4 篇最核心馆藏文献，第 2～3 步用单条批量命令同时扫描多篇 `parsed/*.md` 并提取章节/物理页码（不要逐篇单步漫游，也不要翻查 `releases/` 下的元模型文件）。\n"
        f"{web_rule}\n"
        "科研富格式约定（前端自动解析投射至右侧科研画板，严禁捏造数据）：\n"
        "1. 核心论断导语：对综合性问题，开头用 `> **核心论断**：...` 引用块凝练给出核心结论与关键定量边界（带 `[1]` 角标）。\n"
        "2. 数学与化学公式：化学式、反应方程式、热力学/动力学公式统一使用标准 LaTeX `$...$`（行内，如 `$\\text{Li}_6\\text{PS}_5\\text{Cl}$`）与 `$$...$$`（独立公式块，如 `$$\\Delta G = ...$$`）。\n"
        "3. 工艺链路与机理图解块（```qa-flow JSON 代码块）：当问题涉及 3 个及以上工序衔接、制备流程或因果机理链条时，输出一个 ```qa-flow 块：\n"
        '   `{"title":"...","subtitle":"点击任一工序节点检视输入输出、核心装备与控温窗口","steps":[{"stage":"工序 I","window":"1460–1510 °C","title":"...","summary":"...","inputs":"...","equipment":"...","control":"...","outputs":"...","cite_refs":[1]}],"kpis":[{"label":"...","value":"≤ 80 °C","note":"...","cite_ref":1}]}`\n'
        "4. 定量指标对比图块（```qa-chart JSON 代码块）：当已查馆藏或外部检索文献中包含可对比的多工况/多牌号/多温度梯度定量数据序列时，输出一个 ```qa-chart 块：\n"
        '   `{"title":"...","subtitle":"...","x_axis":["..."],"y_label":"...","y2_label":"...","series":[{"name":"...","type":"line","axis":0,"unit":"mAh/g","data":[162,154,138.6]}],"cite_refs":[1,2]}`（`type` 为 `bar`/`line`，双轴第二量纲设 `axis: 1`）。\n'
        "5. 防幻觉铁律：`qa-flow` 和 `qa-chart` 中的所有数值指标必须 100% 源自已查到的馆藏或外部检索文献，严禁为凑图捏造虚构数据！简单概念解释无多步流程也无对比数据时直接写精炼文字+引文，无需输出图块。\n"
        "引用角标与 `./citations.json` 核验契约（结束本轮回答前必须执行）：\n"
        "- 调用 bash 期间不要输出英文过渡语；最终回答正文中仅用连续数字角标 `[1]`、`[2]` 标明出处，不要在文末提及 `citations.json` 或内部文件名；仅来自 `parsed/*.md` 的连续逐字原话可加双引号引用。\n"
        "- 结束本轮前必须将实际引用的出处数组写入当前目录 `./citations.json`（无引用则写 `[]`）：\n"
        "  - 馆藏项字段：`ref` (int), `source_type` (\"library\"), `domain_id`, `source_id`, `location` (\"物理第N页 ¶n\" 或 \"章节 ¶n\"), `quote` (逐字原句，若仅概括该页内容则留空串 \"\"), `summary` (来源要点概括)。\n"
        "  - 外部项字段：`ref` (int), `source_type` (\"web\"), `title`, `url` (须为当轮 `qa_search.py` 返回的真实 http/https 链接), `snippet`, `source_label`。\n"
        "</workspace_context>\n"
        "</context>\n\n"
    )
