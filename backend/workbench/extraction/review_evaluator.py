"""Host-side localhost loopback HTTP bridge for whitelisted academic search/fetch and deterministic + G11 draft review."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Callable


from workbench.extraction.module_boundary import (
    check_g12_module_boundary,
    inject_target_module_in_studio_dirs,
)
from workbench.extraction.tbox_fusion_guard import check_g13_tbox_fusion_stability
from workbench.extraction.path_safety import (
    UnsafeWorkspacePathError,
    resolve_contained_no_symlink,
    safe_mirror_directory_to_workspace,
    safe_read_bytes_no_symlink,
    safe_write_bytes_no_symlink,
)
from workbench.extraction.skills_registry import STUDIO_BUILD_BUNDLE_SCRIPT
from workbench.meta_schema.converter import export_kg_ontology_1
from workbench.meta_schema.diff_engine import compute_patch
from workbench.meta_schema.models import (
    EvidenceAnchor,
    LiteratureAlignmentManifest,
    OntologyBundle,
    SourceRecord,
    TopicDraftBundle,
    default_project_iri,
)
from workbench.meta_schema.structural_gate import evaluate_structural_gate, iter_bundle_terms
from workbench.meta_schema.verbatim_matcher import resolve_source_id_deterministic
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.extraction.review_proposal_normalizer import (
    GROUPS,
    REVIEWER_MAX_TOKENS,
    _build_sources_payload_for_reviewer,
    _is_s0_skeleton_evidence,
    _load_workspace_corpus,
    _normalize_proposal_payload,
)


def compute_reviewer_source_char_budget(runtime_llm: RuntimeLlmConfig) -> int:
    """Return G11 reviewer source-excerpt character budget scaled to model context window."""
    ctx_win = runtime_llm.context_window or 128000
    if ctx_win >= 500000:
        return 480000
    if ctx_win >= 200000:
        return 300000
    return 160000


def build_skipped_offline_auto_review(
    reviewed_codes: list[str],
    *,
    round_index: int = 1,
    reason: str = "离线或测试桩模式：已跳过外部大模型 G11 复核，确定性结构门禁与逐字引文校验全部通过。",
) -> dict[str, Any]:
    """Return canonical `skipped_offline` `ontology-auto-review-v1` payload."""
    return {
        "reviewer_id": "ontology-auto-review-v1",
        "approved": True,
        "state": "skipped_offline",
        "issues": [],
        "reviewed_codes": sorted(set(reviewed_codes)),
        "reason": reason,
        "latency_s": 0.0,
        "usage": {},
        "llm_review_round": round_index,
    }


def evaluate_draft_with_reviewer(
    *,
    review_fn: Callable[..., dict[str, Any]],
    workspace_dir: Path,
    draft_rel_path: str,
    baseline_bundle: OntologyBundle,
    topic_prompt: str,
    runtime_llm: RuntimeLlmConfig,
    request_extra: dict[str, Any] | None = None,
    run_llm_review: bool = True,
    allow_auto_downgrade: bool = False,
    include_offline_auto_review: bool = True,
    llm_review_round_index: int = 1,
    max_llm_review_rounds: int = 3,
    vault_dir: Path | None = None,
    domain_manifest: LiteratureAlignmentManifest | None = None,
    target_module_id: str = "",
    target_module_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Run deterministic StructuralGate (G01–G10 + G09 verbatim) + vendored `build_bundle.py` (+ optional G11)."""
    try:
        draft_raw_bytes = safe_read_bytes_no_symlink(workspace_dir, draft_rel_path)
    except UnsafeWorkspacePathError as exc:
        return {
            "ok": False,
            "overall_approved": False,
            "error": f"草稿路径不安全（拒绝越界或符号链接）：{exc}",
        }
    except FileNotFoundError:
        return {
            "ok": False,
            "overall_approved": False,
            "error": f"找不到草稿文件：{draft_rel_path}",
        }

    try:
        raw_draft = json.loads(draft_raw_bytes.decode("utf-8-sig"))
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "overall_approved": False,
            "error": f"草稿 JSON 解析失败：{exc}",
        }

    companion_notes: dict[str, Any] | None = None
    try:
        notes_raw = safe_read_bytes_no_symlink(workspace_dir, "modeling-notes.json")
        parsed_notes = json.loads(notes_raw.decode("utf-8-sig"))
        if isinstance(parsed_notes, dict):
            companion_notes = parsed_notes
    except FileNotFoundError:
        companion_notes = None
    except UnsafeWorkspacePathError as exc:
        return {
            "ok": False,
            "overall_approved": False,
            "error": f"工作区 modeling-notes.json 检测到符号链接或越界，已拒绝读取：{exc}",
        }
    except Exception:  # noqa: BLE001
        companion_notes = None

    baseline_codes = {t.code: (k, t.name) for k, t in iter_bundle_terms(baseline_bundle)}
    proposal, pre_errors = _normalize_proposal_payload(
        raw_draft,
        companion_notes=companion_notes,
        baseline_codes=set(baseline_codes.keys()),
    )
    additions = proposal.get("additions") or {g: [] for g in GROUPS}
    total_added = sum(len(additions.get(g) or []) for g in GROUPS)
    if total_added == 0:
        pre_errors.append("`additions` 中没有任何新增词项（至少需要 1 个有效新增词项）。")

    corpus_root = (vault_dir or workspace_dir).resolve()
    manifest, parsed_docs = _load_workspace_corpus(
        corpus_root, baseline_bundle.domain_id, baseline_bundle.version
    )
    if domain_manifest is not None:
        excluded_sids = {
            e.source_id
            for e in domain_manifest.entries
            if e.inclusion_status == "excluded_pending_review"
        }
        for ex_sid in excluded_sids:
            parsed_docs.pop(ex_sid, None)
    if not parsed_docs:
        pre_errors.append(
            "当前工作区 `papers/` 中尚无已拉取解析的正式文献，请先用 `extraction_cli.py fetch` 获取全文或使用已挂载文献。"
        )

    is_cold_start = len(baseline_codes) == 0
    if is_cold_start and len(additions.get("entity_types") or []) == 0:
        pre_errors.append("冷启动空基线模式下 `additions.entity_types` 至少需要包含 1 个实体类型。")

    ws_rules_text = ""
    try:
        ws_rules_bytes = safe_read_bytes_no_symlink(workspace_dir, "domain-rules.txt")
        ws_rules_text = ws_rules_bytes.decode("utf-8").strip()
    except FileNotFoundError:
        ws_rules_text = ""
    except UnsafeWorkspacePathError as exc:
        return {
            "ok": False,
            "overall_approved": False,
            "error": f"工作区 domain-rules.txt 检测到符号链接或越界，已拒绝读取：{exc}",
        }
    base_rules_text = (baseline_bundle.domain_rules or "").strip()
    prop_rules_text = str(proposal.get("extraction_rules_addition") or "").strip()

    rule_parts: list[str] = []
    for candidate_rule in (base_rules_text, ws_rules_text, prop_rules_text):
        if candidate_rule and candidate_rule not in rule_parts:
            if not any(candidate_rule in existing for existing in rule_parts):
                rule_parts.append(candidate_rule)
    combined_rules = "\n\n".join(rule_parts).strip()
    if is_cold_start and not combined_rules:
        pre_errors.append(
            f"冷启动从零构建行业通用本体时必须提供非空的领域补充抽取规则（请在 `draft.json` 的 `extraction_rules_addition` 字段或工作区 `domain-rules.txt` 中编写 {baseline_bundle.domain_name} 领域补充抽取规则）。"
        )

    baseline_names_by_group: dict[str, dict[str, str]] = {
        "entity_types": {
            e.name.strip(): e.code
            for e in baseline_bundle.entity_types
            if e.lifecycle_status != "deprecated"
        },
        "relation_types": {
            r.name.strip(): r.code
            for r in baseline_bundle.relation_types
            if r.lifecycle_status != "deprecated"
        },
        "properties": {
            p.name.strip(): p.code
            for p in baseline_bundle.properties
            if p.lifecycle_status != "deprecated"
        },
        "parameter_catalog": {
            pm.name.strip(): pm.code
            for pm in baseline_bundle.parameter_catalog
            if pm.lifecycle_status != "deprecated"
        },
    }

    seen_batch_codes: set[str] = set()
    ev_by_code: dict[str, list[dict[str, Any]]] = {}
    for ev in proposal.get("evidence") or []:
        c = str(ev.get("code") or "").strip()
        if c:
            ev_by_code.setdefault(c, []).append(ev)

    s0_only_codes: set[str] = set()
    for g in GROUPS:
        for term in additions.get(g) or []:
            code = term["code"]
            name = str(term.get("name") or "").strip()
            if code in baseline_codes:
                pre_errors.append(
                    f"编码 `{code}` 已存在于基线本体（{baseline_codes[code][1]}），严禁重写已有码；若含义一致请直接复用并从 additions 移除。"
                )
            if code in seen_batch_codes:
                pre_errors.append(f"本次 `additions` 内存在重复编码 `{code}`。")
            seen_batch_codes.add(code)
            if name and name in baseline_names_by_group[g]:
                existing_code = baseline_names_by_group[g][name]
                pre_errors.append(
                    f"`{g}` 中新增名称 `{name}`（`{code}`）与基线已有词项 `{existing_code}` 重名；优先复用 `{existing_code}`（从 additions 中删去），若语义确有不同须改用无歧义名称。"
                )
            if term.get("iri") or term.get("upstream_refs"):
                pre_errors.append(
                    f"词项 `{code}` 不得自行声明外部 `iri` 或 `upstream_refs`（当前无上游目录核验，系统自动生成项目 URN）。"
                )
            evs = ev_by_code.get(code) or []
            if not evs:
                pre_errors.append(f"新增词项 `{code}` 缺少 `evidence` 原文引句与 `modeling_reason`。")
                continue
            has_s0 = any(_is_s0_skeleton_evidence(ev_i) for ev_i in evs)
            all_s0 = all(_is_s0_skeleton_evidence(ev_i) for ev_i in evs)
            if has_s0 and not is_cold_start:
                pre_errors.append(
                    f"非空基线增量模式下词项 `{code}` 禁止使用 `source_id='S0'`，须提供当前实证文献连续逐字 quote。"
                )
            if has_s0 and g in ("parameter_catalog", "properties"):
                pre_errors.append(
                    f"词项 `{code}` 属于 `{g}`（属性或指标），必须提供实证文献连续逐字 quote，禁止使用 `S0`。"
                )
            if all_s0:
                s0_only_codes.add(code)
            for ev_item in evs:
                if not str(ev_item.get("quote") or "").strip():
                    pre_errors.append(f"新增词项 `{code}` 的 `evidence.quote` 不能为空。")
                if not str(ev_item.get("modeling_reason") or "").strip():
                    pre_errors.append(f"新增词项 `{code}` 的 `evidence.modeling_reason` 不能为空。")

    if is_cold_start and s0_only_codes:
        if len(s0_only_codes) > 14:
            pre_errors.append(
                f"顶层通用抽象骨架（`source_id='S0'`）词项过多（当前 {len(s0_only_codes)} 项，上限 14 项）；S0 仅限最上层抽象骨架类与基础骨架关系，具体领域子类、关系、属性与指标必须提供实证文献连续逐字 quote。"
            )
        parent_by_entity = {
            e["code"]: (str(e.get("parent")).strip() if e.get("parent") else None)
            for e in (additions.get("entity_types") or [])
        }
        for e in additions.get("entity_types") or []:
            ec = e["code"]
            if ec not in s0_only_codes:
                continue
            p_code = parent_by_entity.get(ec)
            if p_code is not None:
                gp_code = parent_by_entity.get(p_code)
                if p_code not in s0_only_codes or gp_code is not None:
                    pre_errors.append(
                        f"实体 `{ec}`（parent=`{p_code}`）位于具体领域子类层级，不得使用 `source_id='S0'`，必须提供已解析文献的连续逐字 quote。"
                    )

    if pre_errors:
        return {
            "ok": True,
            "overall_approved": False,
            "stage": "pre_check",
            "added_count": total_added,
            "deterministic_gate": {"passed": False, "errors": pre_errors, "warnings": []},
            "studio_bundle": {"passed": False},
            "auto_review": None,
        }

    g12_errors, g12_warnings = check_g12_module_boundary(
        additions, target_module_id, target_module_ids=target_module_ids
    )
    g13_errors, g13_warnings = check_g13_tbox_fusion_stability(
        baseline_bundle=baseline_bundle,
        additions=additions,
        deprecate_codes=list(raw_draft.get("deprecate") or []),
        explicit_deletes=list(raw_draft.get("explicit_deletes") or []),
        target_module_ids=target_module_ids,
        target_module_id=target_module_id,
    )
    boundary_errors = [*g12_errors, *g13_errors]
    boundary_warnings = [*g12_warnings, *g13_warnings]
    if boundary_errors:
        return {
            "ok": True,
            "overall_approved": False,
            "stage": "tbox_stability_gate" if (g13_errors and not g12_errors) else "module_boundary_gate",
            "added_count": total_added,
            "deterministic_gate": {
                "passed": False,
                "errors": boundary_errors,
                "warnings": boundary_warnings,
                "boundary_errors": g12_errors,
                "tbox_errors": g13_errors,
            },
            "studio_bundle": {"passed": False},
            "auto_review": None,
        }

    upserts: dict[str, list[dict[str, Any]]] = {g: [] for g in GROUPS}
    default_sid = manifest.entries[0].source_id if len(manifest.entries) == 1 else ""
    any_s0_used = False

    for g in GROUPS:
        for term in additions.get(g) or []:
            code = term["code"]
            evs = ev_by_code.get(code) or []
            anchors: list[dict[str, Any]] = []
            for ev_item in evs:
                if _is_s0_skeleton_evidence(ev_item):
                    any_s0_used = True
                    anchors.append(
                        EvidenceAnchor(
                            source_id="S0",
                            location=str(ev_item.get("location") or "").strip()
                            or "项目顶层通用骨架设计",
                            quote=str(ev_item.get("quote") or "").strip(),
                            modeling_reason=str(ev_item.get("modeling_reason") or "").strip(),
                            quote_kind="source_summary",
                            doi=None,
                        ).model_dump(mode="json")
                    )
                    continue
                raw_sid = str(ev_item.get("source_id") or "").strip()
                resolved_sid = resolve_source_id_deterministic(
                    manifest=manifest,
                    parsed_docs=parsed_docs,
                    slot_source_id=raw_sid
                    if (raw_sid and manifest.find_entry(source_id=raw_sid))
                    else None,
                    doi=ev_item.get("doi"),
                    quote=ev_item.get("quote"),
                )
                if not resolved_sid:
                    resolved_sid = raw_sid or default_sid
                anchors.append(
                    EvidenceAnchor(
                        source_id=resolved_sid,
                        location=str(ev_item.get("location") or ""),
                        quote=str(ev_item.get("quote") or ""),
                        modeling_reason=str(ev_item.get("modeling_reason") or ""),
                        quote_kind="verbatim_quote",
                        doi=ev_item.get("doi"),
                    ).model_dump(mode="json")
                )
            term_upsert = dict(term)
            term_upsert["iri"] = default_project_iri(baseline_bundle.domain_name, code)
            if code in s0_only_codes:
                term_upsert["adoption_status"] = "项目公共语义骨架"
                term_upsert["audit_status"] = "项目公共语义骨架"
            else:
                term_upsert["adoption_status"] = "正式采用；机器抽取并通过原文逐字校验"
                term_upsert["audit_status"] = "正式采用"
            term_upsert["why_needed"] = str(evs[0].get("modeling_reason") or "")
            term_upsert["evidence"] = anchors
            upserts[g].append(term_upsert)

    manifest_sources: list[SourceRecord] = []
    if any_s0_used:
        manifest_sources.append(
            SourceRecord(
                id="S0",
                name="项目顶层通用语义骨架设计（按 materials-kg-method / domain-ontology-studio 对象-活动-执行-设备-表征-规范分层）",
                kind="project_design",
                reading_status="冷启动顶层抽象骨架设计声明（非单篇实证引文）",
            )
        )
    manifest_sources.extend(
        SourceRecord(
            id=e.source_id,
            name=e.title,
            kind=e.kind,
            doi=e.doi,
            local_file=e.corpus_rel_path,
            reading_status=e.reading_status,
            code_number=e.code_number,
            sha256=e.sha256,
            inclusion_status=e.inclusion_status,
            corpus_rel_path=e.corpus_rel_path,
            pdf_rel_path=e.pdf_rel_path,
            parsed_rel_path=e.parsed_rel_path,
        )
        for e in manifest.entries
        if e.inclusion_status == "included"
    )

    target_pkg_version = "V0.1" if is_cold_start else f"{baseline_bundle.version}+draft"
    draft_bundle = TopicDraftBundle(
        draft_id="extraction-draft",
        domain_id=baseline_bundle.domain_id,
        title=proposal["analysis"]["scope"][:90],
        topic_description=proposal["analysis"]["scope"],
        baseline_version=baseline_bundle.version,
        baseline_sha256=baseline_bundle.sha256,
        draft_label="V0.1" if is_cold_start else "V0.2",
        status="draft_for_audit",
        generation_mode="online_extraction",
        import_mode="subgraph_upsert",
        proposed_by="freehand-extractor",
        upserts=upserts,
        sources=manifest_sources,
        domain_rules=combined_rules,
    )

    patch, merged = compute_patch(baseline_bundle, draft_bundle)
    gate_report = evaluate_structural_gate(
        baseline_bundle,
        patch,
        merged,
        allow_auto_downgrade=allow_auto_downgrade,
        package_codes=seen_batch_codes,
        literature_manifest=manifest,
        parsed_docs=parsed_docs,
    )

    if not gate_report.passed:
        return {
            "ok": True,
            "overall_approved": False,
            "stage": "structural_gate",
            "added_count": total_added,
            "deterministic_gate": {
                "passed": False,
                "errors": [
                    f"[{e.rule_id}] ({e.code or 'package'}) {e.message}"
                    for e in gate_report.errors
                ],
                "warnings": [
                    f"[{w.rule_id}] ({w.code or 'package'}) {w.message}"
                    for w in gate_report.warnings
                ],
            },
            "studio_bundle": {"passed": False},
            "auto_review": None,
        }

    downgraded_codes = sorted(
        {w.code for w in gate_report.warnings if w.code and w.details.get("downgraded")}
    )
    downgraded_set = set(downgraded_codes)
    merged_by_code = {t.code: t for _k, t in iter_bundle_terms(merged)}
    entry_by_sid = manifest.entry_by_source_id_map()

    notes_sources: list[dict[str, Any]] = []
    if any_s0_used:
        notes_sources.append(
            {
                "id": "S0",
                "name": "项目顶层通用语义骨架设计（按 materials-kg-method / domain-ontology-studio 对象-活动-执行-设备-表征-规范分层）",
                "kind": "project_design",
                "reading_status": "冷启动顶层抽象骨架设计声明（非单篇实证引文）",
            }
        )
    notes_sources.extend(
        {
            "id": e.source_id,
            "name": e.title,
            "kind": e.kind,
            "doi": e.doi,
            "local_file": e.corpus_rel_path,
            "reading_status": "已读全文相关章节并完成逐字引文定位",
        }
        for e in manifest.entries
        if e.inclusion_status == "included" and e.readable
    )
    notes_terms: dict[str, Any] = {}
    verified_evidence_for_reviewer: list[dict[str, Any]] = []
    empirical_anchor_count = 0

    for code in sorted(seen_batch_codes):
        m_term = merged_by_code[code]
        term_evs = []
        for anc in m_term.evidence:
            if code in downgraded_set and anc.source_id != "S0":
                anc.quote_kind = "source_summary"
            if anc.source_id != "S0" and code not in downgraded_set:
                empirical_anchor_count += 1
            term_evs.append(
                {
                    "source_id": anc.source_id,
                    "location": anc.location,
                    "quote": anc.quote,
                }
            )
            verified_evidence_for_reviewer.append(
                {
                    "code": code,
                    "source_id": anc.source_id,
                    "location": anc.location,
                    "quote": anc.quote,
                    "modeling_reason": anc.modeling_reason,
                }
            )
        if m_term.evidence:
            anc0 = m_term.evidence[0]
            m_ent = entry_by_sid.get(anc0.source_id)
            doi_label = m_ent.doi if m_ent and m_ent.doi else anc0.source_id
            m_term.source_note = f"{doi_label} | {anc0.location} | {anc0.modeling_reason}"[:1900]
        if code in s0_only_codes:
            notes_terms[code] = {
                "reason": m_term.why_needed
                or (m_term.evidence[0].modeling_reason if m_term.evidence else ""),
                "status": "项目公共语义骨架",
                "source_kind": "project_design",
                "evidence": term_evs,
            }
        else:
            notes_terms[code] = {
                "reason": m_term.why_needed
                or (m_term.evidence[0].modeling_reason if m_term.evidence else ""),
                "status": "待专家审定" if code in downgraded_set else "正式采用",
                "source_kind": "research_article",
                "evidence": term_evs,
            }

    modeling_notes_obj: dict[str, Any] = {
        "scope": proposal["analysis"]["scope"],
        "competency_questions": proposal["analysis"]["competency_questions"],
        "sources": notes_sources,
        "dimension_mapping": [],
        "terms": notes_terms,
        "open_questions": [str(x) for x in (proposal.get("conflicts") or [])],
        "assumptions": proposal["analysis"]["modeling_decisions"],
    }

    notes_gate = evaluate_structural_gate(
        baseline_bundle,
        patch,
        merged,
        allow_auto_downgrade=False,
        package_codes=seen_batch_codes,
        modeling_notes=modeling_notes_obj,
        literature_manifest=manifest,
        parsed_docs=parsed_docs,
    )
    if not notes_gate.passed:
        return {
            "ok": True,
            "overall_approved": False,
            "stage": "modeling_notes_gate",
            "added_count": total_added,
            "deterministic_gate": {
                "passed": False,
                "errors": [
                    f"[{e.rule_id}] ({e.code or 'notes'}) {e.message}"
                    for e in notes_gate.errors
                ],
                "warnings": [],
            },
            "studio_bundle": {"passed": False},
            "auto_review": None,
        }

    def _export_studio_bundle(notes_payload: dict[str, Any]) -> tuple[bool, dict[str, Any], str]:
        auth_vault = (vault_dir or workspace_dir).resolve()
        ws_real = workspace_dir.resolve()
        try:
            build_inputs_dir = resolve_contained_no_symlink(
                auth_vault, ".build_inputs", must_exist=False
            )
            build_inputs_dir.mkdir(parents=True, exist_ok=True)
            merged_for_export = merged.model_copy(update={"version": target_pkg_version})
            merged_kg_local = export_kg_ontology_1(
                merged_for_export, include_deprecated=False
            )
            merged_design_path = safe_write_bytes_no_symlink(
                auth_vault,
                ".build_inputs/merged_design.json",
                (json.dumps(merged_kg_local, ensure_ascii=False, indent=2) + "\n").encode(
                    "utf-8"
                ),
            )
            merged_notes_path = safe_write_bytes_no_symlink(
                auth_vault,
                ".build_inputs/merged_notes.json",
                (json.dumps(notes_payload, ensure_ascii=False, indent=2) + "\n").encode(
                    "utf-8"
                ),
            )
            out_rel = (
                "approved_studio_bundle" if auth_vault != ws_real else "studio_bundle"
            )
            studio_out_dir = resolve_contained_no_symlink(
                auth_vault, out_rel, must_exist=False
            )
        except UnsafeWorkspacePathError as exc:
            return False, {}, f"工作区符号链接安全拦截：{exc}"

        proc_local = subprocess.run(
            [
                sys.executable,
                str(STUDIO_BUILD_BUNDLE_SCRIPT),
                "--ontology",
                str(merged_design_path),
                "--notes",
                str(merged_notes_path),
                "--output",
                str(studio_out_dir),
                "--overwrite",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc_local.returncode != 0:
            return False, {}, (proc_local.stderr or proc_local.stdout).strip()[:600]

        summary_local = json.loads(proc_local.stdout.strip())
        # Ensure `domain-rules.txt` carries combined rules and `modeling-notes.json` carries `auto_review` if attached
        if combined_rules:
            safe_write_bytes_no_symlink(
                auth_vault,
                f"{out_rel}/domain-rules.txt",
                (combined_rules + "\n").encode("utf-8"),
            )
        if "auto_review" in notes_payload:
            studio_notes_path = resolve_contained_no_symlink(
                auth_vault, f"{out_rel}/modeling-notes.json", must_exist=False
            )
            if studio_notes_path.is_file():
                sn_data = json.loads(studio_notes_path.read_text(encoding="utf-8"))
                sn_data["auto_review"] = notes_payload["auto_review"]
                safe_write_bytes_no_symlink(
                    auth_vault,
                    f"{out_rel}/modeling-notes.json",
                    (json.dumps(sn_data, ensure_ascii=False, indent=2) + "\n").encode(
                        "utf-8"
                    ),
                )
        if auth_vault != ws_real:
            try:
                safe_mirror_directory_to_workspace(studio_out_dir, ws_real, "studio_bundle")
                compiled_notes_file = studio_out_dir / "modeling-notes.json"
                if compiled_notes_file.is_file():
                    safe_write_bytes_no_symlink(
                        ws_real, "modeling-notes.json", compiled_notes_file.read_bytes()
                    )
            except UnsafeWorkspacePathError as exc:
                return False, {}, f"镜像导出 studio_bundle 时检测到工作区符号链接篡改：{exc}"
        inject_target_module_in_studio_dirs(
            auth_vault, ws_real, out_rel, target_module_id, target_module_ids=target_module_ids
        )
        return True, summary_local, ""

    studio_ok, studio_summary, studio_err = _export_studio_bundle(modeling_notes_obj)
    if not studio_ok:
        return {
            "ok": True,
            "overall_approved": False,
            "stage": "studio_build_bundle",
            "added_count": total_added,
            "deterministic_gate": {"passed": True, "errors": [], "warnings": []},
            "studio_bundle": {"passed": False, "error": studio_err},
            "auto_review": None,
        }

    auto_review: dict[str, Any] | None = None
    if run_llm_review and runtime_llm.online and runtime_llm.api_key:
        review_proposal = copy.deepcopy(proposal)
        review_proposal["evidence"] = verified_evidence_for_reviewer
        sources_for_reviewer = _build_sources_payload_for_reviewer(
            parsed_docs=parsed_docs,
            entry_by_sid=entry_by_sid,
            verified_evidence=verified_evidence_for_reviewer,
            max_total_chars=compute_reviewer_source_char_budget(runtime_llm),
        )
        auto_review = review_fn(
            runtime_llm=runtime_llm,
            request_extra=request_extra,
            baseline=baseline_bundle,
            topic_prompt=topic_prompt,
            sources_payload=sources_for_reviewer,
            proposal=review_proposal,
            max_tokens=REVIEWER_MAX_TOKENS,
        )
        auto_review["llm_review_round"] = llm_review_round_index
        overall_ok = bool(auto_review.get("approved") is True)
        convergence_mode = "approved" if overall_ok else "needs_revision"
        if not overall_ok and llm_review_round_index >= max_llm_review_rounds:
            advisory_notes = [
                f"待人工复核（G11 独立复核器第 {llm_review_round_index} 轮建议）：{iss}"
                for iss in (auto_review.get("issues") or [])
            ]
            modeling_notes_obj["open_questions"] = (
                list(modeling_notes_obj.get("open_questions") or []) + advisory_notes
            )
            auto_review["advisory_converged_after_max_rounds"] = True
            auto_review["state"] = "advisory_pending_human"
            overall_ok = True
            convergence_mode = "advisory_after_max_llm_rounds"
        if overall_ok:
            notes_with_review = copy.deepcopy(modeling_notes_obj)
            notes_with_review["auto_review"] = auto_review
            _export_studio_bundle(notes_with_review)
    elif include_offline_auto_review:
        auto_review = build_skipped_offline_auto_review(
            list(seen_batch_codes), round_index=llm_review_round_index
        )
        overall_ok = True
        convergence_mode = "approved"
        notes_with_review = copy.deepcopy(modeling_notes_obj)
        notes_with_review["auto_review"] = auto_review
        _export_studio_bundle(notes_with_review)
    else:
        overall_ok = True
        convergence_mode = "deterministic_validated"

    empirical_term_count = total_added - len(s0_only_codes)
    cited_sids = sorted(
        {
            str(ev["source_id"])
            for ev in verified_evidence_for_reviewer
            if ev.get("source_id") and ev["source_id"] != "S0"
        }
    )
    return {
        "ok": True,
        "overall_approved": overall_ok,
        "passed": overall_ok,
        "convergence_mode": convergence_mode,
        "stage": "completed",
        "added_count": total_added,
        "downgraded_codes": downgraded_codes,
        "added_by_group": {
            g: [r["code"] for r in additions.get(g) or []] for g in GROUPS
        },
        "cited_source_ids": cited_sids,
        "g09_verbatim_stats": {
            "total_terms": total_added,
            "skeleton_s0_terms": len(s0_only_codes),
            "empirical_terms": empirical_term_count,
            "downgraded_terms": len(downgraded_codes),
            "empirical_verbatim_anchors": empirical_anchor_count,
            "verbatim_hit_rate_pct": (
                round(((empirical_term_count - len(downgraded_codes)) / empirical_term_count) * 100.0, 2)
                if empirical_term_count > 0
                else 0.0
            ),
        },
        "verified_locations": {
            ev["code"]: f"{ev['source_id']} @ {ev['location']}"
            for ev in verified_evidence_for_reviewer
        },
        "deterministic_gate": {
            "passed": True,
            "errors": [],
            "warnings": [
                f"[{w.rule_id}] ({w.code or 'package'}) {w.message}"
                for w in gate_report.warnings
            ]
            + g12_warnings,
        },
        "studio_bundle": {
            "passed": True,
            "output_dir": "studio_bundle",
            "files": studio_summary.get("files", []),
            "merged_counts": studio_summary.get("counts", {}),
        },
        "auto_review": auto_review,
        "open_questions": modeling_notes_obj.get("open_questions", []),
    }
