"""Atomic `draft.json` read/upsert/patch/remove operations with instant schema & G09 verbatim checks.

Shared between `extraction_cli.py draft ...` (v1 CLI) and native `draft_edit` tool (v2).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from workbench.extraction.path_safety import (
    UnsafeWorkspacePathError,
    resolve_contained_no_symlink,
    safe_read_bytes_no_symlink,
    safe_write_bytes_no_symlink,
)

GROUPS = ("entity_types", "relation_types", "properties", "parameter_catalog")
_PLACEHOLDER_UNITS = frozenset({"", "待定", "tbd", "unknown", "n/a", "na", "none", "null", "?", "-"})


def resolve_safe_draft_path(workspace_dir: Path, draft_rel: str = "draft.json") -> Path:
    """Anchor draft file access strictly inside `workspace_dir`, rejecting absolute paths, `..`, and symlinks."""
    raw = str(draft_rel or "").strip()
    if not raw or "\\" in raw or Path(raw).is_absolute():
        raise ValueError(f"非法草稿路径（仅允许当前工作区内相对路径）：{draft_rel!r}")
    try:
        target = resolve_contained_no_symlink(workspace_dir, raw, must_exist=False)
    except UnsafeWorkspacePathError as exc:
        raise ValueError(f"草稿路径越界或包含符号链接：{exc}") from exc
    ws_real = workspace_dir.resolve()
    if target == ws_real or not target.is_relative_to(ws_real):
        raise ValueError(f"草稿路径越出工作区根目录：{draft_rel!r}")
    if target.exists() and (target.is_symlink() or target.is_dir()):
        raise ValueError(f"草稿目标不能为符号链接或目录：{draft_rel!r}")
    return target


def _empty_draft() -> dict[str, Any]:
    return {
        "analysis": {
            "scope": "",
            "competency_questions": [],
            "modeling_decisions": [],
        },
        "extraction_rules_addition": "",
        "additions": {g: [] for g in GROUPS},
        "evidence": [],
        "conflicts": [],
    }


def _atomic_write_json(workspace_dir: Path, draft_rel: str, doc: dict[str, Any]) -> None:
    target = resolve_safe_draft_path(workspace_dir, draft_rel)
    rel = str(target.relative_to(workspace_dir.resolve()))
    data = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    try:
        safe_write_bytes_no_symlink(workspace_dir, rel, data)
    except UnsafeWorkspacePathError as exc:
        raise ValueError(f"拒绝写入不安全草稿路径：{exc}") from exc


def load_draft_doc(workspace_dir: Path, draft_rel: str = "draft.json") -> dict[str, Any]:
    """Load `draft.json` safely inside `workspace_dir`, or return canonical empty draft skeleton if absent."""
    p = resolve_safe_draft_path(workspace_dir, draft_rel)
    if not p.is_file():
        return _empty_draft()
    try:
        raw_bytes = safe_read_bytes_no_symlink(workspace_dir, p.relative_to(workspace_dir.resolve()))
    except UnsafeWorkspacePathError as exc:
        raise ValueError(f"拒绝读取不安全草稿路径：{exc}") from exc
    raw = json.loads(raw_bytes.decode("utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("draft.json top-level must be a JSON object")
    doc = _empty_draft()
    if isinstance(raw.get("analysis"), dict):
        doc["analysis"].update(raw["analysis"])
    if isinstance(raw.get("extraction_rules_addition"), str):
        doc["extraction_rules_addition"] = raw["extraction_rules_addition"]
    raw_add = raw.get("additions") if isinstance(raw.get("additions"), dict) else {}
    for g in GROUPS:
        doc["additions"][g] = [dict(x) for x in (raw_add.get(g) or []) if isinstance(x, dict)]
    doc["evidence"] = [dict(x) for x in (raw.get("evidence") or []) if isinstance(x, dict)]
    doc["conflicts"] = list(raw.get("conflicts") or [])
    return doc


def _load_paper_texts(workspace_dir: Path) -> dict[str, str]:
    texts: dict[str, str] = {}
    for sub in ("papers", "sources"):
        d = workspace_dir / sub
        if not d.is_dir():
            continue
        for md in sorted(d.glob("*.md")):
            sid = md.stem
            if sid not in texts:
                try:
                    texts[sid] = md.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
    return texts


def _check_quote_verbatim(quote: str, source_id: str, paper_texts: dict[str, str]) -> dict[str, Any]:
    q = (quote or "").strip()
    sid = (source_id or "").strip()
    if not q:
        return {"matched": False, "stage": "empty_quote", "source_id": sid}
    if sid.upper() == "S0":
        return {"matched": True, "stage": "s0_skeleton", "source_id": "S0"}
    candidates = [(sid, paper_texts[sid])] if sid in paper_texts else list(paper_texts.items())
    for csid, raw in candidates:
        if q in raw:
            return {"matched": True, "stage": "exact", "source_id": csid}
    # Try normalized whitespace/unicode via verbatim_matcher if importable
    try:
        from workbench.meta_schema.verbatim_matcher import (
            VerbatimAmbiguityError,
            locate_quote_in_document,
            parse_structured_markdown,
        )

        for csid, raw in candidates:
            doc = parse_structured_markdown(raw, source_id=csid)
            try:
                m = locate_quote_in_document(doc, q)
                if m is not None:
                    return {"matched": True, "stage": str(m.stage), "source_id": csid}
            except VerbatimAmbiguityError:
                return {"matched": True, "stage": "exact_multi", "source_id": csid}
    except Exception:  # noqa: BLE001
        pass
    return {"matched": False, "stage": "not_found", "source_id": sid}


def _validate_term_fields(group: str, item: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    code = str(item.get("code") or "").strip()
    name = str(item.get("name") or "").strip()
    defn = str(item.get("definition") or "").strip()
    if not code:
        errs.append("missing required field 'code'")
    if not name:
        errs.append(f"{code}: missing required field 'name'")
    if not defn:
        errs.append(f"{code}: missing required field 'definition'")
    if item.get("iri") or item.get("upstream_refs"):
        errs.append(f"{code}: do not declare external 'iri' or 'upstream_refs'")
    if group == "relation_types":
        if not item.get("source") or not item.get("target"):
            errs.append(f"{code}: relation_types requires non-empty 'source' and 'target' lists")
    elif group == "properties":
        if not item.get("owners"):
            errs.append(f"{code}: properties requires non-empty 'owners' list")
        if not str(item.get("datatype") or "").strip():
            errs.append(f"{code}: properties requires 'datatype'")
    elif group == "parameter_catalog":
        units = item.get("units")
        if not isinstance(units, list) or not units:
            errs.append(f"{code}: parameter_catalog requires non-empty 'units' list")
        else:
            for u in units:
                us = str(u or "").strip()
                if us.lower() in _PLACEHOLDER_UNITS or us.lower().startswith("enum:"):
                    errs.append(f"{code}: invalid/placeholder unit {u!r} (use grounded physical unit or '1')")
    return errs


def draft_show(
    workspace_dir: Path,
    *,
    draft_rel: str = "draft.json",
    codes: list[str] | None = None,
    summary_only: bool = False,
) -> dict[str, Any]:
    """Read and summarize `draft.json` cleanly (rejecting traversal/symlinks; never errors on missing file)."""
    p = resolve_safe_draft_path(workspace_dir, draft_rel)
    if not p.is_file():
        return {"ok": True, "exists": False, "counts": {g: 0 for g in GROUPS}, "total_terms": 0}
    doc = load_draft_doc(workspace_dir, draft_rel)
    counts = {g: len(doc["additions"][g]) for g in GROUPS}
    wanted = {c.strip() for c in (codes or []) if c and c.strip()}
    if wanted:
        matched_terms: list[dict[str, Any]] = []
        for g in GROUPS:
            for it in doc["additions"][g]:
                if it.get("code") in wanted:
                    matched_terms.append({"group": g, **it})
        matched_ev = [e for e in doc["evidence"] if e.get("code") in wanted]
        return {
            "ok": True,
            "exists": True,
            "requested": sorted(wanted),
            "terms": matched_terms,
            "evidence": matched_ev,
        }
    if summary_only:
        index: dict[str, list[dict[str, Any]]] = {}
        for g in GROUPS:
            index[g] = [
                {
                    "code": it.get("code"),
                    "name": it.get("name"),
                    "module": it.get("module"),
                    **({"parent": it.get("parent")} if g == "entity_types" else {}),
                    **({"units": it.get("units")} if g == "parameter_catalog" else {}),
                }
                for it in doc["additions"][g]
            ]
        return {
            "ok": True,
            "exists": True,
            "counts": counts,
            "total_terms": sum(counts.values()),
            "analysis": doc["analysis"],
            "terms_index": index,
            "evidence_count": len(doc["evidence"]),
        }
    return {
        "ok": True,
        "exists": True,
        "counts": counts,
        "total_terms": sum(counts.values()),
        "draft": doc,
    }


def _upsert_evidence(doc: dict[str, Any], ev_items: list[dict[str, Any]], *, replace_codes: bool = False) -> None:
    if replace_codes:
        incoming_codes = {str(e.get("code") or "").strip() for e in ev_items if isinstance(e, dict) and e.get("code")}
        doc["evidence"] = [e for e in doc["evidence"] if str(e.get("code") or "").strip() not in incoming_codes]
    for ev in ev_items:
        if not isinstance(ev, dict) or not ev.get("code"):
            continue
        code = str(ev["code"]).strip()
        sid = str(ev.get("source_id") or "").strip()
        quote = str(ev.get("quote") or "").strip()
        replaced = False
        for idx, existing in enumerate(doc["evidence"]):
            if existing.get("code") == code and (
                (existing.get("source_id") == sid and existing.get("quote") == quote) or replace_codes
            ):
                doc["evidence"][idx] = dict(ev)
                replaced = True
                break
        if not replaced:
            doc["evidence"].append(dict(ev))


def draft_upsert(
    workspace_dir: Path,
    payload: dict[str, Any],
    *,
    draft_rel: str = "draft.json",
    readonly_guarded: bool = False,
) -> dict[str, Any]:
    """Atomically upsert single item or full batch payload into `draft.json` with instant G09 check."""
    if readonly_guarded:
        return {
            "ok": False,
            "readonly_guarded": True,
            "error": "当前为普通对话只读轮次，严禁修改 draft.json。请先向用户列出具体拟改方案并询问确认，或提醒用户使用 /refine 指令。",
        }
    if not isinstance(payload, dict):
        return {"ok": False, "error": "upsert payload must be a JSON object"}

    doc = load_draft_doc(workspace_dir, draft_rel)
    touched_codes: list[str] = []
    field_warnings: list[str] = []

    if isinstance(payload.get("analysis"), dict):
        for k in ("scope", "competency_questions", "modeling_decisions"):
            if k in payload["analysis"]:
                doc["analysis"][k] = payload["analysis"][k]

    if isinstance(payload.get("extraction_rules_addition"), str):
        rules_val = payload["extraction_rules_addition"].strip()
        doc["extraction_rules_addition"] = rules_val
        if rules_val:
            try:
                existing_rules = safe_read_bytes_no_symlink(workspace_dir, "domain-rules.txt").decode(
                    "utf-8", errors="replace"
                ).strip()
            except FileNotFoundError:
                existing_rules = ""
            except UnsafeWorkspacePathError as exc:
                raise ValueError(f"domain-rules.txt 检测到符号链接或越界：{exc}") from exc
            if not existing_rules:
                safe_write_bytes_no_symlink(workspace_dir, "domain-rules.txt", (rules_val + "\n").encode("utf-8"))
            elif rules_val not in existing_rules:
                safe_write_bytes_no_symlink(
                    workspace_dir,
                    "domain-rules.txt",
                    (existing_rules + "\n\n" + rules_val + "\n").encode("utf-8"),
                )

    if isinstance(payload.get("conflicts"), list):
        doc["conflicts"] = list(payload["conflicts"])

    def _apply_one(group: str, raw_item: dict[str, Any]) -> None:
        if group not in GROUPS:
            field_warnings.append(f"unknown group {group!r}")
            return
        item = dict(raw_item)
        code = str(item.get("code") or "").strip()
        if not code:
            field_warnings.append(f"{group}: item missing 'code'")
            return
        field_warnings.extend(_validate_term_fields(group, item))
        # Remove from any other group if moved, or update in place in target group
        for og in GROUPS:
            if og != group:
                doc["additions"][og] = [x for x in doc["additions"][og] if x.get("code") != code]
        lst = doc["additions"][group]
        for idx, existing in enumerate(lst):
            if existing.get("code") == code:
                lst[idx] = item
                break
        else:
            lst.append(item)
        if code not in touched_codes:
            touched_codes.append(code)

    # Mode A: single item {"group": "...", "item": {...}, "evidence": {...}|[...]}
    if payload.get("group") and isinstance(payload.get("item"), dict):
        _apply_one(str(payload["group"]), payload["item"])
    # Mode B: batch {"additions": {"entity_types": [...], ...}, "evidence": [...]}
    if isinstance(payload.get("additions"), dict):
        for g in GROUPS:
            for it in payload["additions"].get(g) or []:
                if isinstance(it, dict):
                    _apply_one(g, it)
    # Optional inline evidence
    raw_ev = payload.get("evidence")
    ev_list: list[dict[str, Any]] = []
    if isinstance(raw_ev, dict):
        ev_list = [raw_ev]
    elif isinstance(raw_ev, list):
        ev_list = [e for e in raw_ev if isinstance(e, dict)]
    if ev_list:
        _upsert_evidence(doc, ev_list, replace_codes=bool(payload.get("replace_evidence", True)))

    _atomic_write_json(workspace_dir, draft_rel, doc)

    # Instant G09 verbatim feedback for touched codes
    paper_texts = _load_paper_texts(workspace_dir)
    ev_by_code: dict[str, list[dict[str, Any]]] = {}
    for e in doc["evidence"]:
        c = str(e.get("code") or "").strip()
        if c:
            ev_by_code.setdefault(c, []).append(e)

    g09_status: dict[str, Any] = {}
    for code in touched_codes:
        evs = ev_by_code.get(code) or []
        if not evs:
            g09_status[code] = {"matched": False, "stage": "missing_evidence"}
        else:
            checks = [_check_quote_verbatim(str(e.get("quote") or ""), str(e.get("source_id") or ""), paper_texts) for e in evs]
            best = next((c for c in checks if c["matched"]), checks[0])
            g09_status[code] = best

    counts = {g: len(doc["additions"][g]) for g in GROUPS}
    return {
        "ok": True,
        "action": "upsert",
        "touched_codes": touched_codes,
        "counts": counts,
        "field_warnings": field_warnings,
        "g09_check": g09_status,
    }


def draft_patch_fields(
    workspace_dir: Path,
    *,
    code: str,
    fields: dict[str, Any],
    evidence: dict[str, Any] | list[dict[str, Any]] | None = None,
    draft_rel: str = "draft.json",
    readonly_guarded: bool = False,
) -> dict[str, Any]:
    """Surgically patch selected fields of an existing term in `draft.json`, preserving all other fields/terms."""
    if readonly_guarded:
        return {
            "ok": False,
            "readonly_guarded": True,
            "error": "当前为普通对话只读轮次，严禁修改 draft.json。请先向用户列出具体拟改方案并询问确认，或提醒用户使用 /refine 指令。",
        }
    target = (code or "").strip()
    if not target:
        return {"ok": False, "error": "patch requires non-empty 'code'"}
    doc = load_draft_doc(workspace_dir, draft_rel)

    found_group: str | None = None
    found_item: dict[str, Any] | None = None
    for g in GROUPS:
        for it in doc["additions"][g]:
            if it.get("code") == target:
                found_group = g
                found_item = it
                break
        if found_item is not None:
            break

    if found_item is None or found_group is None:
        return {"ok": False, "error": f"code {target!r} not found in draft.json additions"}

    for k, v in (fields or {}).items():
        if k in ("code", "iri", "upstream_refs"):
            continue
        found_item[k] = v

    if evidence is not None:
        ev_items = [evidence] if isinstance(evidence, dict) else [e for e in evidence if isinstance(e, dict)]
        for e in ev_items:
            e.setdefault("code", target)
        _upsert_evidence(doc, ev_items, replace_codes=True)

    field_warnings = _validate_term_fields(found_group, found_item)
    _atomic_write_json(workspace_dir, draft_rel, doc)

    paper_texts = _load_paper_texts(workspace_dir)
    evs = [e for e in doc["evidence"] if e.get("code") == target]
    if not evs:
        g09 = {"matched": False, "stage": "missing_evidence"}
    else:
        checks = [_check_quote_verbatim(str(e.get("quote") or ""), str(e.get("source_id") or ""), paper_texts) for e in evs]
        g09 = next((c for c in checks if c["matched"]), checks[0])

    return {
        "ok": True,
        "action": "patch_fields",
        "code": target,
        "group": found_group,
        "updated_item": found_item,
        "field_warnings": field_warnings,
        "g09_check": g09,
    }


def draft_remove(
    workspace_dir: Path,
    *,
    codes: list[str],
    draft_rel: str = "draft.json",
    readonly_guarded: bool = False,
) -> dict[str, Any]:
    """Atomically remove term(s) from `draft.json` and cascade-clean their evidence and dangling links."""
    if readonly_guarded:
        return {
            "ok": False,
            "readonly_guarded": True,
            "error": "当前为普通对话只读轮次，严禁修改 draft.json。请先向用户列出具体拟改方案并询问确认，或提醒用户使用 /refine 指令。",
        }
    targets = {c.strip() for c in (codes or []) if c and c.strip()}
    if not targets:
        return {"ok": False, "error": "remove requires at least one code"}
    doc = load_draft_doc(workspace_dir, draft_rel)

    removed_terms: list[str] = []
    cascade_removed: list[str] = []

    for g in GROUPS:
        kept = []
        for it in doc["additions"][g]:
            c = str(it.get("code") or "")
            if c in targets:
                removed_terms.append(c)
            else:
                kept.append(it)
        doc["additions"][g] = kept

    # Cascade-remove relations/properties whose source/target/owners exclusively depended on removed entity codes
    all_removed = set(removed_terms) | targets
    kept_rels = []
    for rel in doc["additions"]["relation_types"]:
        srcs = [s for s in (rel.get("source") or []) if s not in all_removed]
        tgts = [t for t in (rel.get("target") or []) if t not in all_removed]
        if not srcs or not tgts:
            rc = str(rel.get("code") or "")
            if rc:
                cascade_removed.append(rc)
                all_removed.add(rc)
        else:
            rel["source"] = srcs
            rel["target"] = tgts
            kept_rels.append(rel)
    doc["additions"]["relation_types"] = kept_rels

    kept_props = []
    for prop in doc["additions"]["properties"]:
        owners = [o for o in (prop.get("owners") or []) if o not in all_removed]
        if not owners:
            pc = str(prop.get("code") or "")
            if pc:
                cascade_removed.append(pc)
                all_removed.add(pc)
        else:
            prop["owners"] = owners
            kept_props.append(prop)
    doc["additions"]["properties"] = kept_props

    ev_before = len(doc["evidence"])
    doc["evidence"] = [e for e in doc["evidence"] if str(e.get("code") or "") not in all_removed]
    ev_removed = ev_before - len(doc["evidence"])

    _atomic_write_json(workspace_dir, draft_rel, doc)
    counts = {g: len(doc["additions"][g]) for g in GROUPS}
    return {
        "ok": True,
        "action": "remove",
        "removed_codes": sorted(set(removed_terms)),
        "cascade_removed_codes": sorted(set(cascade_removed)),
        "evidence_removed_count": ev_removed,
        "counts": counts,
    }


__all__ = [
    "GROUPS",
    "draft_patch_fields",
    "draft_remove",
    "draft_show",
    "draft_upsert",
    "load_draft_doc",
    "resolve_safe_draft_path",
]
