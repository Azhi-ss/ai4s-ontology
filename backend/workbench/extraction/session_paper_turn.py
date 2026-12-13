"""Multi-turn conversational ontology-building session service (2-stage paper selection, direct bypass, FreeHand continuation, private draft & gated submission)."""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path
import re
import time
from typing import Any, Literal

import httpx

from workbench.extraction.academic_search import parallel_academic_search
from workbench.extraction.job_manager import resolve_extraction_llm
from workbench.extraction.review_bridge import _extract_json_object
from workbench.extraction.session_store import (
    append_extraction_session_message,
    update_extraction_session_record,
)
from workbench.governance.store import read_literature_manifest, utc_now_iso
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.extraction.session_target_and_vault import (
    SESSION_STAGE_LABELS,
    _CN_EN_TOPIC_HINTS,
    EventCallback,
    TurnAction,
    _infer_cold_start_domain_heuristic,
)


def _is_direct_bypass_utterance(text: str, *, has_uploaded_materials: bool) -> bool:
    """Detect whether the user's first message explicitly requests skipping selection wait (`直通旁路`)."""
    t = (text or "").strip().lower()
    if not t:
        return False
    direct_phrases = (
        "直接抽",
        "全自动",
        "自己挑论文",
        "你自己挑",
        "一步跑完",
        "不用等我确认",
        "无需确认",
        "跳过选文",
        "直接跑完初稿",
        "直接出初稿",
        "直接建本体",
        "直接生成草稿",
    )
    if any(p in t for p in direct_phrases):
        return True
    if has_uploaded_materials:
        upload_direct_phrases = (
            "按上传",
            "基于上传",
            "根据上传",
            "抽这篇",
            "从这篇",
            "根据这篇",
            "用这篇",
            "抽完给我看",
            "开始建本体",
            "开始抽取",
        )
        if any(p in t for p in upload_direct_phrases):
            return True
    return False


def _is_selection_confirmation_utterance(text: str) -> bool:
    """Detect whether an `awaiting_selection` reply confirms starting ontology extraction vs continuing paper search/discussion."""
    t = (text or "").strip().lower()
    if not t:
        return False
    discussion_only_markers = (
        "再搜",
        "补搜",
        "重搜",
        "换一批",
        "换个关键词",
        "有没有关于",
        "先别抽",
        "暂不抽",
        "不要开始",
    )
    confirm_markers = (
        "确认选文",
        "确认并开始",
        "开始建本体",
        "开始抽取",
        "开抽",
        "直接抽",
        "跑吧",
        "抽吧",
        "生成草稿",
        "出初稿",
        "就用这",
        "就按这",
        "可以开始",
        "没问题，开始",
    )
    if any(cm in t for cm in confirm_markers):
        return True
    if any(dm in t for dm in discussion_only_markers):
        return False
    short_confirms = {"确认", "可以", "好的", "没问题", "行", "ok", "yes", "go", "开始"}
    cleaned = re.sub(r"[，。！？!.,\s]+", "", t)
    return cleaned in short_confirms


def classify_session_turn_intent(
    session: dict[str, Any],
    *,
    user_text: str,
    action: TurnAction = "auto",
    direct_bypass: bool = False,
) -> Literal["paper_selection", "start_extraction", "refine"]:
    """Route a user message turn into fast paper selection, initial extraction, or multi-turn FreeHand refinement."""
    if action == "search_only":
        return "paper_selection"
    if session.get("has_private_draft"):
        return "refine"
    if action == "refine":
        return "refine" if session.get("has_private_draft") else "start_extraction"
    if action == "start_extraction" or direct_bypass:
        return "start_extraction"

    has_uploads = any(
        isinstance(m, dict) and m.get("readable") for m in (session.get("materials") or [])
    )
    if session.get("status") == "idle":
        if _is_direct_bypass_utterance(user_text, has_uploaded_materials=has_uploads):
            return "start_extraction"
        return "paper_selection"

    if _is_selection_confirmation_utterance(user_text):
        return "start_extraction"
    return "paper_selection"


def _plan_academic_search_queries(
    *,
    user_text: str,
    domain_name: str,
    mode: str,
    existing_topic: str,
    runtime_llm: RuntimeLlmConfig | None,
    request_extra: dict[str, Any] | None,
    use_stub: bool,
) -> dict[str, Any]:
    """Generate English 4-source search queries and modeling scope boundary summary (fast 1-shot LLM or deterministic fallback)."""
    combined = f"{domain_name} {existing_topic} {user_text}".strip()

    # Fast online planning call when LLM is available (~1.5s, strictly bounded timeout)
    if (
        not use_stub
        and runtime_llm is not None
        and runtime_llm.online
        and runtime_llm.api_key
        and runtime_llm.base_url
    ):
        sys_msg = (
            "你是材料与科学行业本体（TBox）文献检索规划助手。根据用户的中文或英文建模议题，输出紧凑 JSON："
            '{"queries":["1到2条高召回英文学术检索式（3-7个英文核心专业词，不要布尔括号堆砌）"],'
            '"inferred_domain_name":"简洁中文领域名（如钛合金、固态电解质）",'
            '"topic_summary":"一句话建模议题摘要（不超过50字）",'
            '"scope_boundary":"拟建TBox概念范围与排除边界（明确只建通用对象/工艺/表征/指标类，排除具体样品编号、炉批号与单次实测值，不超过120字）"}。'
            "只返回合法 JSON。"
        )
        usr_msg = (
            f"模式：{mode}\n当前领域名：{domain_name or '待归纳'}\n"
            f"已有议题：{existing_topic or '无'}\n用户本轮输入：{user_text}"
        )
        try:
            with httpx.Client(timeout=14.0) as client:
                resp = client.post(
                    runtime_llm.base_url.rstrip("/") + "/chat/completions",
                    headers={"Authorization": f"Bearer {runtime_llm.api_key}"},
                    json={
                        "model": runtime_llm.model,
                        "messages": [
                            {"role": "system", "content": sys_msg},
                            {"role": "user", "content": usr_msg},
                        ],
                        "temperature": 0.1,
                        "max_tokens": 512,
                        **(request_extra or {}),
                    },
                )
                if resp.status_code == 200:
                    content = (
                        ((resp.json().get("choices") or [{}])[0].get("message") or {}).get("content")
                        or ""
                    )
                    parsed = _extract_json_object(content)
                    raw_qs = [
                        str(q).strip()
                        for q in (parsed.get("queries") or [])
                        if isinstance(q, str) and str(q).strip()
                    ]
                    if raw_qs:
                        return {
                            "queries": raw_qs[:2],
                            "inferred_domain_name": str(
                                parsed.get("inferred_domain_name") or domain_name or ""
                            ).strip(),
                            "topic_summary": str(
                                parsed.get("topic_summary") or existing_topic or user_text[:60]
                            ).strip(),
                            "scope_boundary": str(
                                parsed.get("scope_boundary")
                                or "聚焦可复用工艺工序、结构特征、表征活动与物理单位指标类（TBox），排除具体试样批次与单次实验数值。"
                            ).strip(),
                        }
        except Exception:  # noqa: BLE001
            pass

    # Deterministic keyword planner fallback
    queries: list[str] = []
    for cn_kw, en_q, _slug in _CN_EN_TOPIC_HINTS:
        if cn_kw in combined:
            queries.append(en_q)
            if len(queries) >= 2:
                break

    ascii_phrases = re.findall(r"[A-Za-z][A-Za-z0-9\-/+]{2,}(?:\s+[A-Za-z][A-Za-z0-9\-/+]{2,})*", user_text)
    if ascii_phrases:
        en_joined = " ".join(ascii_phrases[:4]).strip()
        if en_joined and en_joined not in queries:
            queries.insert(0, en_joined)

    if not queries:
        queries.append(f"{domain_name or 'materials'} processing microstructure characterization")

    return {
        "queries": queries[:2],
        "inferred_domain_name": domain_name,
        "topic_summary": (existing_topic or user_text.strip())[:72],
        "scope_boundary": (
            f"围绕「{(existing_topic or user_text.strip())[:48]}」构建通用工艺/结构/表征概念与带单位指标目录（TBox），"
            "排除具体样品编号、商用设备型号及单次实验测量值。"
        ),
    }


def _describe_oa_status(cand: dict[str, Any]) -> str:
    if cand.get("source_kind") == "uploaded":
        return str(cand.get("oa_status_label") or "本地已上传全文")
    if cand.get("has_jats_xml") and cand.get("pmcid"):
        return f"PMC JATS XML 全文直取 ({cand['pmcid']})"
    if cand.get("fetchable_via_whitelist") and cand.get("oa_pdf_url"):
        return "白名单 OA PDF 全文可拉取"
    if cand.get("fetchable_via_whitelist") and cand.get("arxiv_id"):
        return f"arXiv OA PDF 可拉取 ({cand['arxiv_id']})"
    if cand.get("already_in_manifest") and cand.get("manifest_inclusion_status") == "included":
        return f"领域库内已收录全文 ({cand.get('manifest_source_id')})"
    if cand.get("is_oa"):
        return "开放获取（非白名单直链，建议上传 PDF/XML）"
    return "仅元数据（闭源或无直链，需上传本地全文）"


def _build_recommendation_reason(cand: dict[str, Any], topic_summary: str) -> str:
    sources_str = " / ".join(cand.get("sources_hit") or []) or "学术源"
    if cand.get("has_jats_xml") and cand.get("pmcid"):
        return f"由 {sources_str} 召回，具备 Europe PMC 标准结构化 JATS XML 全文，可直接按章节段落提取逐字原句支撑「{topic_summary[:26]}」。"
    if cand.get("fetchable_via_whitelist"):
        return f"由 {sources_str} 召回，开放获取全文可通过平台学术白名单直接拉取并核验文件头，适合作为实证概念与单位依据。"
    if cand.get("already_in_manifest") and cand.get("manifest_inclusion_status") == "included":
        return f"已收录于当前领域正式文献库（{cand.get('manifest_source_id')}），具备现成分段解析全文。"
    return f"由 {sources_str} 召回的相关文献元数据；因无白名单开放全文直链，默认不勾选自动拉取（如有本地 PDF 可回形针上传）。"


def _apply_natural_language_selection_adjustments(
    user_text: str,
    candidates: list[dict[str, Any]],
) -> bool:
    """Apply natural-language paper selection tweaks like '去掉第2篇' / '只留第1篇' / '选上第3篇'."""
    t = (user_text or "").strip()
    changed = False

    only_m = re.findall(r"只(?:留|选|保留|用)第?\s*([0-9、,，和与\s]+)\s*篇", t)
    if only_m:
        nums = {int(n) for seg in only_m for n in re.findall(r"\d+", seg)}
        if nums:
            for idx, c in enumerate(candidates, start=1):
                c["selected"] = idx in nums
            return True

    drop_m = re.findall(r"(?:去掉|取消|不要|删掉|剔除)第?\s*([0-9、,，和与\s]+)\s*篇", t)
    for seg in drop_m:
        for n_str in re.findall(r"\d+", seg):
            idx = int(n_str) - 1
            if 0 <= idx < len(candidates):
                candidates[idx]["selected"] = False
                changed = True

    add_m = re.findall(r"(?:加上|选上|勾选|保留|纳入)第?\s*([0-9、,，和与\s]+)\s*篇", t)
    for seg in add_m:
        for n_str in re.findall(r"\d+", seg):
            idx = int(n_str) - 1
            if 0 <= idx < len(candidates):
                candidates[idx]["selected"] = True
                changed = True

    return changed


def _run_paper_selection_turn(
    *,
    data_dir: Path,
    session: dict[str, Any],
    user_text: str,
    selected_candidate_ids: list[str] | None,
    use_stub: bool,
    emit: EventCallback,
) -> dict[str, Any]:
    """Execute a fast paper search & candidate selection turn (`awaiting_selection`, no long FreeHand run)."""
    sid = str(session["session_id"])
    t0 = time.monotonic()
    emit("stage", {"stage": "planning_search", "stage_label": SESSION_STAGE_LABELS["planning_search"]})

    runtime_llm: RuntimeLlmConfig | None = None
    request_extra: dict[str, Any] = {}
    if not use_stub:
        runtime_llm, request_extra = resolve_extraction_llm(data_dir)

    mode = str(session["mode"])
    did = str(session["domain_id"] or "").strip()
    dname = str(session["domain_name"] or "").strip()
    bver = str(session["baseline_version"] or ("0.0.0" if mode == "cold_start" else ""))

    plan = _plan_academic_search_queries(
        user_text=user_text,
        domain_name=dname,
        mode=mode,
        existing_topic=str(session.get("topic_summary") or ""),
        runtime_llm=runtime_llm,
        request_extra=request_extra,
        use_stub=use_stub,
    )

    if mode == "cold_start":
        if not dname and plan.get("inferred_domain_name"):
            dname = str(plan["inferred_domain_name"]).strip()
        if not did or not dname:
            inferred_did, inferred_dname = _infer_cold_start_domain_heuristic(
                data_dir, user_text, dname
            )
            did = did or inferred_did
            dname = dname or inferred_dname
        bver = "0.0.0"

    existing_cands = [
        copy.deepcopy(c) for c in (session.get("candidate_papers") or []) if isinstance(c, dict)
    ]
    if selected_candidate_ids is not None:
        sel_set = {c.strip() for c in selected_candidate_ids if c and c.strip()}
        for c in existing_cands:
            c["selected"] = str(c.get("candidate_id") or "") in sel_set

    # Check if the user is purely toggling numbered items on an already-populated candidate list without asking to search
    is_pure_toggle = (
        session.get("status") == "awaiting_selection"
        and len(existing_cands) > 0
        and not any(k in user_text for k in ("搜", "查", "检索", "search", "换一批", "补充"))
        and _apply_natural_language_selection_adjustments(user_text, existing_cands)
    )

    manifest = read_literature_manifest(data_dir, did) if did else None
    searched_queries_info: list[str] = []

    if is_pure_toggle:
        merged_cands = existing_cands
    else:
        emit(
            "stage",
            {
                "stage": "searching_papers",
                "stage_label": f"四源并行学术检索中（{'；'.join(plan['queries'])}）",
            },
        )
        uploaded_cands = [c for c in existing_cands if c.get("source_kind") == "uploaded"]
        prev_search_cands = [c for c in existing_cands if c.get("source_kind") != "uploaded"]
        seen_keys: set[str] = set()
        for uc in uploaded_cands:
            key = str(uc.get("doi") or uc.get("source_id") or uc.get("title") or "").lower()
            if key:
                seen_keys.add(key)

        fresh_search_cands: list[dict[str, Any]] = []
        for q in plan["queries"]:
            s_res = parallel_academic_search(
                q,
                limit=6,
                manifest=manifest,
                stub_mode=use_stub,
            )
            searched_queries_info.append(f"`{q}`（召回 {s_res.get('deduplicated_count', 0)} 篇）")
            for raw_item in s_res.get("results") or []:
                if not isinstance(raw_item, dict):
                    continue
                if raw_item.get("manifest_inclusion_status") == "excluded_pending_review":
                    continue
                dedup_key = str(
                    raw_item.get("doi")
                    or raw_item.get("pmcid")
                    or raw_item.get("arxiv_id")
                    or raw_item.get("title")
                    or ""
                ).strip().lower()
                if not dedup_key or dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                cid_hash = hashlib.sha256(dedup_key.encode("utf-8")).hexdigest()[:8]
                can_fetch = bool(
                    raw_item.get("fetchable_via_whitelist")
                    or (
                        raw_item.get("already_in_manifest")
                        and raw_item.get("manifest_inclusion_status") == "included"
                    )
                )
                card = {
                    "candidate_id": f"cand_{cid_hash}",
                    "source_kind": (
                        "domain"
                        if raw_item.get("already_in_manifest")
                        and raw_item.get("manifest_inclusion_status") == "included"
                        else "search"
                    ),
                    "source_id": raw_item.get("manifest_source_id"),
                    "title": raw_item.get("title") or "Untitled Article",
                    "authors": list(raw_item.get("authors") or [])[:4],
                    "year": raw_item.get("year"),
                    "journal": raw_item.get("journal") or "",
                    "doi": raw_item.get("doi"),
                    "pmcid": raw_item.get("pmcid"),
                    "arxiv_id": raw_item.get("arxiv_id"),
                    "oa_pdf_url": raw_item.get("oa_pdf_url"),
                    "sources_hit": list(raw_item.get("sources_hit") or []),
                    "is_oa": bool(raw_item.get("is_oa")),
                    "has_jats_xml": bool(raw_item.get("has_jats_xml")),
                    "fetchable_via_whitelist": can_fetch,
                    "oa_status_label": _describe_oa_status(raw_item),
                    "recommendation_reason": _build_recommendation_reason(
                        raw_item, str(plan["topic_summary"])
                    ),
                    "selected": False,
                }
                fresh_search_cands.append(card)

        # Keep previously selected search candidates if this was a supplementary search ("补搜/再搜")
        is_supplementary = session.get("status") == "awaiting_selection" and any(
            k in user_text for k in ("补搜", "再搜", "另外", "加上", "补充")
        )
        kept_prev: list[dict[str, Any]] = []
        if is_supplementary:
            for pc in prev_search_cands:
                if pc.get("selected"):
                    pkey = str(
                        pc.get("doi") or pc.get("pmcid") or pc.get("arxiv_id") or pc.get("title") or ""
                    ).strip().lower()
                    if pkey not in {
                        str(
                            fc.get("doi") or fc.get("pmcid") or fc.get("arxiv_id") or fc.get("title") or ""
                        ).strip().lower()
                        for fc in fresh_search_cands
                    }:
                        kept_prev.append(pc)

        # Auto-select top 2~3 fetchable OA candidates (preferring JATS XML fulltext first)
        fresh_search_cands.sort(
            key=lambda c: (
                1 if c.get("has_jats_xml") else 0,
                1 if c.get("fetchable_via_whitelist") else 0,
                int(c.get("year") or 0),
            ),
            reverse=True,
        )
        target_auto_pick = 3 if mode == "cold_start" else 2
        auto_picked = sum(1 for uc in uploaded_cands if uc.get("selected")) + len(kept_prev)
        for fc in fresh_search_cands:
            if fc.get("fetchable_via_whitelist") and auto_picked < target_auto_pick:
                fc["selected"] = True
                auto_picked += 1

        merged_cands = uploaded_cands + kept_prev + fresh_search_cands[:8]
        _apply_natural_language_selection_adjustments(user_text, merged_cands)

    selected_count = sum(1 for c in merged_cands if c.get("selected"))
    fetchable_count = sum(1 for c in merged_cands if c.get("fetchable_via_whitelist"))
    elapsed_s = round(time.monotonic() - t0, 2)

    topic_summary = str(plan.get("topic_summary") or session.get("topic_summary") or user_text[:60])
    scope_boundary = str(plan.get("scope_boundary") or session.get("scope_boundary") or "")
    next_title = str(session["title"])
    next_is_default = bool(session["is_default_title"])
    if next_is_default:
        prefix = dname or did or "新领域"
        next_title = f"{prefix}：{topic_summary[:24]}"
        next_is_default = False

    query_line = (
        f"- **四源学术检索**：{'；'.join(searched_queries_info)}，共整理 **{len(merged_cands)} 篇**候选文献（其中 **{fetchable_count} 篇**可直接白名单拉取或已入库，当前默认勾选 **{selected_count} 篇**）。\n"
        if searched_queries_info
        else f"- **候选文献调整**：已按指令更新勾选状态（当前已勾选 **{selected_count} / {len(merged_cands)} 篇**）。\n"
    )
    target_desc = (
        f"从零建新领域「**{dname}**」（冷启动基线 `0.0.0` → `V0.1`）"
        if mode == "cold_start"
        else f"已有领域增量「**{dname}**」（锁定基线 `{bver}`）"
    )
    reply_md = (
        f"已完成目标分析与候选文献检索（耗时 {elapsed_s:.1f}s）：\n\n"
        f"- **锁定建模目标**：{target_desc}\n"
        f"- **拟建概念范围与边界**：{scope_boundary}\n"
        f"{query_line}\n"
        "请在下方候选文献卡片中核对勾选（也可继续拖拽上传本地 PDF/XML，或直接输入自然语言增删改关键词补搜）；确认无误后点击 **「确认选文并开始建本体」**（或直接回复“确认开抽”）。"
    )

    assistant_msg = append_extraction_session_message(
        data_dir,
        sid,
        role="assistant",
        turn_kind="paper_selection",
        content=reply_md,
        candidate_papers=merged_cands,
        progress_logs=[f"[{utc_now_iso()}] 候选文献检索完成，等待确认选文（已勾选 {selected_count} 篇）。"],
    )
    updated_sess = update_extraction_session_record(
        data_dir,
        sid,
        {
            "title": next_title,
            "is_default_title": next_is_default,
            "target_locked": True,
            "domain_id": did,
            "domain_name": dname,
            "baseline_version": bver,
            "status": "awaiting_selection",
            "stage": "awaiting_selection",
            "stage_label": SESSION_STAGE_LABELS["awaiting_selection"],
            "topic_summary": topic_summary,
            "scope_boundary": scope_boundary,
            "candidate_papers": merged_cands,
            "last_error": None,
        },
    )
    emit("stage", {"stage": "awaiting_selection", "stage_label": SESSION_STAGE_LABELS["awaiting_selection"]})
    return {
        "turn_kind": "paper_selection",
        "assistant_message": assistant_msg,
        "session": updated_sess,
    }
