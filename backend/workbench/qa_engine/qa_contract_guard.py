"""Minimal-engineering QA harness guardrails: variant routing, turn-end contract check, and 429 retry proxy."""

from __future__ import annotations

import json
import os
from pathlib import Path
import random
import re
import time
import urllib.error
from typing import Any

from workbench.meta_schema.atlas_v1 import normalize_module_id
from workbench.qa_engine.citation_verifier import verify_turn_citations_json
from workbench.qa_engine.qa_turn_controller import detect_qa_output_anomalies
from workbench.qa_engine.freehand_runtime import providers as fh_providers
from workbench.qa_engine.graph_loader import load_optional_bundle
from workbench.qa_engine.module_guard import (
    BANNED_BOUNDARY_JARGON,
    extract_primary_locked_module,
)
from workbench.qa_engine.offline_bash import sse_frame
from workbench.qa_engine.trace_extractor import build_scopes_context_block

VALID_HARNESS_VARIANTS = ("baseline", "v1", "v2")
DEFAULT_HARNESS_VARIANT = "v2"

_FENCED_BLOCK_RE = re.compile(r"```([a-zA-Z0-9_-]+)[ \t]*\n(.*?)```", re.DOTALL)
_INLINE_REF_RE = re.compile(r"\[(\d{1,2})\](?!\()")
_CAMEL_CODE_RE = re.compile(r"\b[A-Z][a-z]+[A-Z][A-Za-z0-9]*\b")

_INTERNAL_LEAK_TOKENS = (
    "citations.json",
    "catalog.md",
    "qa_search.py",
    "qa_cite.py",
    "literature-manifest.json",
    "$ontology_data_dir",
    "$freehand_session",
    "freehand_runtime",
)

_ALLOWED_SCI_TOKENS = frozenset(
    {
        "LiFePO",
        "LiMnFePO",
        "NaCl",
        "AlMg",
        "AlCu",
        "AlZn",
        "AlSi",
        "AlLi",
        "FeCr",
        "FeNi",
        "FeSi",
        "FeP",
        "DeForm",
        "ThermoCalc",
        "BoxBehnken",
        "PhreeqC",
    }
)

_LEAD_REFUSAL_RE = re.compile(
    r"(?:未涉及|未收录|没有记载|未见记载|无任何记载|没有[^。\n]{0,20}(?:原文|研究|数据|报道|文献|记录|成分标准))"
)

_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504, 529})


def resolve_qa_harness_variant(explicit: str | None = None) -> str:
    """Resolve active QA harness variant (`baseline` | `v1` | `v2`), defaulting safely."""
    raw = (explicit or os.environ.get("QA_HARNESS_VARIANT") or DEFAULT_HARNESS_VARIANT).strip().lower()
    if raw in VALID_HARNESS_VARIANTS:
        return raw
    return DEFAULT_HARNESS_VARIANT


def build_harness_prompt_addendum(
    variant: str,
    *,
    scopes: list[dict[str, Any]],
    web_search_enabled: bool = False,
) -> str:
    """Return concise harness operational addendum for `v1` / `v2`; empty string for `baseline`."""
    if variant not in ("v1", "v2"):
        return ""

    locked = extract_primary_locked_module(scopes)
    lock_id = locked["module_id"] if locked else ""

    if variant == "v1":
        tool_rules = (
            "【极简引用写入工具与检索稳健性约定】\n"
            "- 严禁使用 bash heredoc（`<<EOF` / `<<'EOF'`）或在只读目录中直接 `> ./citations.json`（沙箱会报 Operation not permitted）；\n"
            "- 统一使用内置原子命令写入并当场校验引文（不依赖当前工作目录）：\n"
            '  * 逐条添加/更新：`python3 "$FREEHAND_SESSION/qa_cite.py" add --ref 1 --domain <domain_id> --source <source_id> --location "物理第N页 ¶n" --quote "<原文连续逐字短句>" --summary "<要点>"`\n'
            '  * 批量写入：`python3 "$FREEHAND_SESSION/qa_cite.py" set --json \'[{"ref":1,"source_type":"library",...}]\'\'`（或先写 `$TMPDIR/cites.json` 再 `--file "$TMPDIR/cites.json"`）\n'
            '  * 无引用/拒答清空：`python3 "$FREEHAND_SESSION/qa_cite.py" clear`\n'
            "- 每次运行 `qa_cite.py` 会立即反馈每条是否 `VERIFIED (verbatim_quote)`；如见 `WARN`，请从对应 `parsed/*.md` 复制精确连续原文后重新写入。\n"
            "- 检索温度/单位时注意 PDF 解析可能含 Unicode 空格或符号差异（如 `400 ◦ C` / `400 °C` / `400℃`），建议用数字核心词（如 `400`、`900`）搭配上下文检索以免漏检。\n"
        )
    else:
        web_hint = (
            "本轮已开启联网补充，馆藏未覆盖时可用 `bash` 运行 `python3 qa_search.py`。"
            if web_search_enabled
            else "本轮已关闭联网补充，严禁运行 `qa_search.py`。"
        )
        tool_rules = (
            "【强 Schema 馆藏直读与原子引文工具（优先于 bash）】\n"
            "- 优先使用原生工具 `library_read`（`action`: `catalog` / `search` / `read`）查目录、做 Unicode 符号归一检索（自动兼容 `400 °C`/`400 ◦ C`/`400℃`、`19 µm`/`19 um`）与精读原文段落；仅在需复杂脚本计算或联网补充时回退 `bash`。\n"
            "- 检索具体文献证据时，先用 `library_read(action='search', ...)` 定位目标文献与页码，必要时用 `library_read(action='read', source_id=..., start_block=...)` 读完整实验条件上下文，避免断章取义。\n"
            "- 结束回答前务必调用原生工具 `submit_citations` 提交本轮引文数组（无引用或拒答传 `citations: []`），工具会原子写入并当场返回每条 `verbatim_quote` 逐字命中结果；若某条提示 `WARN`，请直接复制 `library_read` 返回的连续原句重新调用 `submit_citations`。\n"
            "- 证据强约束：正文、表格与 `qa-flow`/`qa-chart` 中给出的每一组关键数值与实验条件，都必须能被你提交的逐字 `quote` 直接支撑；原文未给出的补充数值或对照实验绝不凭记忆扩写！\n"
            f"- {web_hint}\n"
        )

    boundary_rules = (
        "【契约零失误铁律】\n"
        "1. 诚实拒答零凑引文与零借用无关数值：若用户核心询问的特定牌号、标准号、材料体系或工艺在已锁定领域的入库馆藏中确实未覆盖（0 命中），"
        "请直接诚实说明「当前所选领域的入库文献未涉及该内容」，清空引文（`[]`），正文中**不加 `[k]` 角标、不硬凑无关替代工艺/文献的具体数值、表格或图表**。\n"
        f"2. 分流块严格边界：仅当问题核心明确归属不同于当前知识库专题（{lock_id or '当前专题'}）的其他专题时，才输出 ```qa-module-redirect 引导切换；"
        "严禁输出 `target_module_id == current_module_id` 的自分流，也严禁在已正常作答或本专题馆藏空白拒答的正文末尾附带 `qa-module-redirect`。\n"
        "3. 零内部泄露与零工程黑话：最终回答正文中严禁出现 `citations.json`、`CATALOG.md`、`qa_search.py`、`qa_cite.py`、`library_read`、`submit_citations`、`parsed/` 等内部文件名、工具名或英文驼峰本体类名；"
        "也严禁出现「本会话锁定的是」「锁定范围」「越界代答」「表征执行事件」「被观测的制备工艺动作」「客观本体域」「认知观测域」「Ontic」「Epistemic」等生硬内部黑话，一律用自然平实的工程师语言表达。\n"
    )
    return "\n" + tool_rules + boundary_rules


def _collect_bundle_codes(data_dir: Path, scopes: list[dict[str, Any]]) -> set[str]:
    codes: set[str] = set()
    for sc in scopes or []:
        did = str(sc.get("domain_id") or "").strip()
        ver = str(sc.get("version") or "").strip() or None
        if not did:
            continue
        try:
            bundle = load_optional_bundle(data_dir, did, ver)
        except Exception:  # noqa: BLE001
            bundle = None
        if bundle is None:
            continue
        for grp in (
            bundle.entity_types,
            bundle.relation_types,
            bundle.properties,
            bundle.parameter_catalog,
        ):
            for term in grp:
                if term.code and len(term.code) >= 4:
                    codes.add(term.code)
    return codes


def check_qa_turn_contract(
    *,
    answer_text: str,
    citations: list[dict[str, Any]],
    scopes: list[dict[str, Any]],
    data_dir: Path,
    session_dir: Path,
) -> list[str]:
    """Sub-20ms deterministic end-state contract verifier; returns concrete violation descriptions."""
    issues: list[str] = []
    answer = (answer_text or "").strip()
    if not answer:
        return ["empty_answer: 最终回复为空，请直接输出完整专业回答。"]

    locked = extract_primary_locked_module(scopes)
    locked_mid = locked["module_id"] if locked else ""

    # 1. Fenced qa-* blocks JSON & semantic checks
    blocks: list[tuple[str, str]] = []
    for m in _FENCED_BLOCK_RE.finditer(answer):
        blocks.append((m.group(1).strip().lower(), m.group(2).strip()))
    prose = _FENCED_BLOCK_RE.sub("", answer)
    if re.search(r"```qa-(?:flow|chart|module-redirect)\b", prose, re.I):
        issues.append("unclosed_qa_block: 存在未闭合的 ```qa-flow / qa-chart / qa-module-redirect 代码块，请补全闭合 ```。")

    redirect_objs: list[dict[str, Any]] = []
    for lang, body in blocks:
        if lang not in ("qa-flow", "qa-chart", "qa-module-redirect"):
            continue
        try:
            obj = json.loads(body)
        except json.JSONDecodeError as exc:
            issues.append(f"broken_{lang}_json: ```{lang} 代码块不是合法 JSON ({exc.msg})，请修复 JSON 语法。")
            continue
        if not isinstance(obj, dict):
            issues.append(f"non_object_{lang}: ```{lang} 顶层必须是 JSON 对象。")
            continue
        if lang == "qa-flow":
            if not isinstance(obj.get("steps"), list) or not obj["steps"]:
                issues.append("qa-flow_missing_steps: ```qa-flow 缺少非空 steps 数组。")
        elif lang == "qa-chart":
            if not isinstance(obj.get("x_axis"), list) or not isinstance(obj.get("series"), list) or not obj["series"]:
                issues.append("qa-chart_missing_fields: ```qa-chart 缺少 x_axis 或非空 series 数组。")
        elif lang == "qa-module-redirect":
            tgt = str(obj.get("target_module_id") or "").strip().upper()
            st = str(obj.get("target_status") or "").strip()
            if not obj.get("domain_id") or not tgt or st not in ("mounted", "unbuilt"):
                issues.append("qa-module-redirect_invalid: 缺少 domain_id / target_module_id / target_status(mounted|unbuilt)。")
            else:
                redirect_objs.append(obj)
                if locked_mid and tgt == locked_mid:
                    issues.append(
                        f"self_redirect: 输出了 target_module_id={tgt} 与当前锁定模块 {locked_mid} 相同的自分流块！"
                        "问题既属当前模块，请删除该 qa-module-redirect 代码块。"
                    )

    # 2. Inline [k] citation alignment
    inline_refs = {int(m.group(1)) for m in _INLINE_REF_RE.finditer(prose)}
    verified_refs = {
        int(c["ref"]) for c in (citations or []) if isinstance(c, dict) and c.get("ref") is not None
    }
    dangling = sorted(inline_refs - verified_refs)
    if dangling:
        issues.append(
            f"dangling_refs={dangling}: 正文使用了角标 {dangling}，但 citations.json 中未通过核验（缺失或写入失败）。"
            "请先用工具正确提交对应引用，或删除无出处的角标。"
        )

    # 3. Contradictory redirect + citations
    if redirect_objs and verified_refs:
        issues.append(
            "mixed_redirect_and_citations: 同时输出了跨模块分流块 qa-module-redirect 与引文回答。"
            "若问题确实跨模块，请清空引文并仅输出分流说明；若问题属于当前模块并已作答，请删除 qa-module-redirect 代码块。"
        )

    # 4. Internal workspace/code leaks
    low = answer.lower()
    leaked_toks = [tok for tok in _INTERNAL_LEAK_TOKENS if tok in low]
    bundle_codes = _collect_bundle_codes(data_dir, scopes)
    leaked_codes = sorted(
        {
            tok
            for tok in _CAMEL_CODE_RE.findall(prose)
            if tok in bundle_codes and tok not in _ALLOWED_SCI_TOKENS
        }
    )
    if leaked_toks or leaked_codes:
        issues.append(
            f"internal_leak(tokens={leaked_toks}, codes={leaked_codes[:4]}): 正文泄露了内部文件名或英文驼峰本体类名，"
            "请全部改写为自然专业中文并删除所有内部文件名/脚本名提及。"
        )

    # 4b. Robotic internal scope/boundary jargon ban (SA-10)
    jargon_hits = [
        tok for tok in BANNED_BOUNDARY_JARGON if tok.lower() in prose.lower()
    ]
    if jargon_hits:
        issues.append(
            f"boundary_jargon_leak(terms={jargon_hits[:4]}): 正文使用了生硬内部工程/本体术语 {jargon_hits[:4]}，"
            "请全部改写为自然平实的工程师中文（例如「当前打开的是『…』知识库，完整内容收录在『…』知识库，可点下方建议条切换查看」）。"
        )

    # 5. Library verbatim quote health check (only when [k] + citations.json are used)
    lib_cites = [c for c in (citations or []) if isinstance(c, dict) and c.get("source_type") == "library"]
    non_verbatim = [
        int(c["ref"])
        for c in lib_cites
        if c.get("ref") is not None and str(c.get("quote_kind") or "") != "verbatim_quote"
    ]
    if lib_cites and inline_refs and non_verbatim and (session_dir / "citations.json").is_file():
        issues.append(
            f"non_verbatim_quotes(refs={sorted(non_verbatim)}): 馆藏引用 {sorted(non_verbatim)} 未逐字命中原文（降级为 source_summary）。"
            "请从对应原文中复制精确连续原句（含原标点与空格）更新引用并重新输出干净回答。"
        )

    # 6. Refusal lead padded with spurious citations
    lead_window = prose[:360]
    if (
        not redirect_objs
        and len(lib_cites) > 0
        and _LEAD_REFUSAL_RE.search(lead_window)
        and len(inline_refs) <= len(lib_cites)
    ):
        raw_cpath = session_dir / "citations.json"
        if raw_cpath.is_file():
            issues.append(
                "spurious_citations_on_refusal: 你的核心论断已明确指出所问目标在当前入库文献中未涉及/未收录，"
                "但仍附带了无关馆藏的引用角标。若核心问题确实在馆藏中无记载，请清空引文([])、删除所有 `[k]` 角标及无关替代工艺的具体数值/表格/图表，"
                "仅简洁诚实说明检索情况与馆藏未涉及；若馆藏实际包含所问数据，请直接作答而非宣称未涉及。"
            )

    issues.extend(
        detect_qa_output_anomalies(
            answer_text=answer,
            verified_citations=citations,
            redirect_objs=redirect_objs,
        )
    )
    return issues


def build_contract_repair_prompt(
    issues: list[str],
    *,
    variant: str,
    locked_module_id: str | None = None,
) -> str:
    """Format concise 1-shot self-heal instruction injected on contract failure."""
    bullet_lines = "\n".join(f"{i}. {msg}" for i, msg in enumerate(issues, 1))
    cite_hint = (
        "如需修改或清空引文，请调用 `submit_citations` 工具；"
        if variant == "v2"
        else '如需修改或清空引文，请运行 `python3 "$FREEHAND_SESSION/qa_cite.py" clear` 或 `add`/`set`（严禁使用 heredoc）；'
    )
    mod_hint = f"（当前锁定模块：{locked_module_id}）" if locked_module_id else ""
    return (
        f"[harness 终态契约自检未通过{mod_hint}] 发现以下客观契约问题，请完成最后 1 次修复并输出**完整、干净的最终中文回答**"
        "（严禁提及本次自检、内部工具/文件名或任何已删除的错误数值，严禁附带空代码块或修订说明）：\n"
        f"{bullet_lines}\n"
        f"修复提示：{cite_hint}完成后直接给出最终完整正文。"
    )


class RetryingProviderProxy:
    """Zero-vendor-diff proxy adding jittered exponential backoff on HTTP 429/5xx and transient stream errors."""

    def __init__(
        self,
        inner: Any,
        *,
        max_retries: int = 4,
        deadline_monotonic: float | None = None,
    ) -> None:
        self._inner = inner
        self._max_retries = max(0, int(max_retries))
        self._deadline_monotonic = deadline_monotonic

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            if self._deadline_monotonic is not None and time.monotonic() >= self._deadline_monotonic:
                raise TimeoutError("QA turn hard deadline exceeded before model request")
            try:
                return self._inner.send(agent, token, kind)
            except fh_providers.HTTPStatusError as exc:
                last_exc = exc
                if exc.status not in _RETRYABLE_STATUS_CODES or attempt >= self._max_retries:
                    raise
                delay = getattr(exc, "retry_after", None)
                wait_s = float(delay) if isinstance(delay, (int, float)) and delay > 0 else min(1.5 * (2**attempt), 16.0)
                wait_s += random.uniform(0.1, 0.7)
            except (
                fh_providers.IncompleteStream,
                urllib.error.URLError,
                TimeoutError,
                ConnectionError,
                OSError,
            ) as exc:
                last_exc = exc
                if attempt >= self._max_retries:
                    raise
                wait_s = min(1.5 * (2**attempt), 12.0) + random.uniform(0.1, 0.7)

            if self._deadline_monotonic is not None:
                rem = self._deadline_monotonic - time.monotonic()
                if rem <= 0.5:
                    raise TimeoutError(
                        f"QA turn hard deadline exceeded during retry backoff ({last_exc})"
                    ) from last_exc
                wait_s = min(wait_s, max(0.05, rem - 0.5))

            if hasattr(agent, "meta") and isinstance(agent.meta, dict):
                agent.meta["throttle_waits"] = int(agent.meta.get("throttle_waits") or 0) + 1
                agent.meta["throttle_wait_s"] = round(
                    float(agent.meta.get("throttle_wait_s") or 0.0) + wait_s, 3
                )
            time.sleep(wait_s)
        assert last_exc is not None
        raise last_exc


def wrap_provider_with_retry(
    provider: Any,
    *,
    max_retries: int = 4,
    deadline_monotonic: float | None = None,
) -> Any:
    """Wrap a live FreeHand provider with resilient 429/5xx backoff without touching `freehand_runtime/`."""
    if isinstance(provider, RetryingProviderProxy):
        return provider
    return RetryingProviderProxy(
        provider,
        max_retries=max_retries,
        deadline_monotonic=deadline_monotonic,
    )


def compose_initial_submit_text(
    *,
    variant: str,
    effective_scopes: list[dict[str, str]],
    web_search_enabled: bool,
    user_text: str,
) -> str:
    """Build first-turn `<context>` + optional harness addendum + user prompt."""
    ctx_block = build_scopes_context_block(
        effective_scopes, web_search_enabled=web_search_enabled
    )
    addendum = build_harness_prompt_addendum(
        variant,
        scopes=effective_scopes,
        web_search_enabled=web_search_enabled,
    )
    if addendum and "</workspace_context>" in ctx_block:
        ctx_block = ctx_block.replace(
            "</workspace_context>", f"{addendum}</workspace_context>", 1
        )
    return ctx_block + user_text


def run_agent_with_contract_heal(
    *,
    agent: Any,
    submit_text: str,
    variant: str,
    is_offline: bool,
    cancel_ev: Any,
    emitted_chunks: list[str],
    ev_queue: Any,
    data_dir: Path,
    session_dir: Path,
    persisted_scopes: list[dict[str, str]],
    corpus_dir: Path | None,
    web_search_enabled: bool,
    bridge: Any,
    primary_mod: str,
    default_max_turns: int,
    deadline_monotonic: float | None = None,
) -> tuple[str, str, bool, list[str]]:
    """Run `agent.submit` and perform at most 1 deterministic contract self-heal pass for v1/v2."""
    if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
        raise TimeoutError("QA turn hard deadline exceeded before submit")
    agent.cfg["max_cost_usd"] = None
    st, summary = agent.submit(submit_text)
    if (
        variant not in ("v1", "v2")
        or is_offline
        or cancel_ev.is_set()
        or st not in ("replied", "done")
    ):
        return st, summary, False, []

    draft_ans = summary.strip() or "".join(emitted_chunks).strip()
    rec_urls = dict(bridge.recorded_urls) if bridge is not None else {}
    draft_cites = verify_turn_citations_json(
        data_dir=data_dir,
        session_dir=session_dir,
        answer_text=draft_ans,
        scopes=persisted_scopes,
        corpus_dir=corpus_dir,
        web_search_enabled=web_search_enabled,
        recorded_web_urls=rec_urls,
        offline_stub=is_offline,
    )
    issues = check_qa_turn_contract(
        answer_text=draft_ans,
        citations=draft_cites,
        scopes=persisted_scopes,
        data_dir=data_dir,
        session_dir=session_dir,
    )
    if not issues or cancel_ev.is_set():
        return st, summary, False, []
    if deadline_monotonic is not None:
        rem = deadline_monotonic - time.monotonic()
        if rem <= 1.0:
            raise TimeoutError("QA turn hard deadline exhausted before contract self-heal")
        if rem < 18.0:
            return st, summary, False, issues

    emitted_chunks.clear()
    ev_queue.put(
        sse_frame("reset", {"reason": "contract_self_heal", "issues": issues})
    )
    prev_max = int(agent.cfg.get("max_turns") or default_max_turns)
    agent.cfg["max_turns"] = min(prev_max, 4)
    heal_prompt = build_contract_repair_prompt(
        issues,
        variant=variant,
        locked_module_id=primary_mod or None,
    )
    try:
        st2, summary2 = agent.submit(heal_prompt)
    finally:
        agent.cfg["max_turns"] = prev_max
    return st2, summary2, True, issues


def normalize_effective_scopes(
    *,
    scopes: list[dict[str, str]] | None,
    domain_id: str,
    domain_name: str,
    version: str,
) -> list[dict[str, str]]:
    """Normalize incoming domain/module scopes into canonical dicts."""
    out: list[dict[str, str]] = []
    for sc in scopes or []:
        did = str(sc.get("domain_id") or "").strip()
        if not did:
            continue
        item: dict[str, str] = {
            "domain_id": did,
            "version": str(sc.get("version") or "").strip(),
            "display_name": str(sc.get("display_name") or sc.get("domain_name") or did).strip(),
        }
        mid = normalize_module_id(sc.get("module_id")) or ""
        if mid:
            item["module_id"] = mid
        out.append(item)
    if not out and domain_id:
        out = [{"domain_id": domain_id, "version": version, "display_name": domain_name or domain_id}]
    return out


__all__ = [
    "DEFAULT_HARNESS_VARIANT",
    "RetryingProviderProxy",
    "VALID_HARNESS_VARIANTS",
    "build_contract_repair_prompt",
    "build_harness_prompt_addendum",
    "check_qa_turn_contract",
    "compose_initial_submit_text",
    "normalize_effective_scopes",
    "resolve_qa_harness_variant",
    "run_agent_with_contract_heal",
    "wrap_provider_with_retry",
]
