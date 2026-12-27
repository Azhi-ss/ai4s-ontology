"""Native strong-schema FreeHand tools (`draft_edit`, `validate_draft`) mounted via `agent.extra_tools` (v2).

Zero modifications to `freehand_runtime/`: plugs directly into `agent.extra_tools` and
`agent.tool_handlers` alongside read-only `ontology_graph`, executing in host memory (<50ms).
"""

from __future__ import annotations

import json
from pathlib import Path
import time
from typing import Any, Callable

from workbench.extraction.draft_ops import (
    GROUPS,
    draft_patch_fields,
    draft_remove,
    draft_show,
    draft_upsert,
    resolve_safe_draft_path,
)
from workbench.extraction.path_safety import UnsafeWorkspacePathError, safe_write_bytes_no_symlink
from workbench.extraction.review_bridge import evaluate_and_review_draft
from workbench.meta_schema.models import LiteratureAlignmentManifest, OntologyBundle
from workbench.qa_engine.freehand_runtime import agent as fh_agent
from workbench.qa_engine.llm_config import RuntimeLlmConfig

DRAFT_EDIT_TOOL_NAME = "draft_edit"
VALIDATE_DRAFT_TOOL_NAME = "validate_draft"


def draft_edit_tool_spec() -> dict[str, Any]:
    """Return FreeHand-compatible strong-schema tool spec for atomic in-memory `draft.json` operations."""
    return {
        "type": "function",
        "name": DRAFT_EDIT_TOOL_NAME,
        "description": (
            "Read or atomically edit workspace `draft.json` directly in memory (<5ms) with instant schema & G09 "
            "verbatim quote verification. Prefer this over bash/Python scripts for inspecting (`show`), creating/updating "
            "(`upsert`), surgically patching (`patch_fields`), or removing (`remove`) terms in `draft.json`. "
            "In plain-chat readonly turns, write actions return a clear readonly notice without modifying `draft.json`."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "description": {
                    "type": "string",
                    "description": "Concise 5-15 word summary of this draft operation.",
                },
                "action": {
                    "type": "string",
                    "enum": ["show", "upsert", "patch_fields", "remove"],
                    "description": (
                        "show: inspect draft.json (full, summary=true, or codes=[...]); "
                        "upsert: atomically create/update single item (group+item) or batch (analysis+additions+evidence); "
                        "patch_fields: surgically update selected fields/evidence of one existing `code` without touching other terms; "
                        "remove: delete `codes` and cascade-clean evidence & dangling links."
                    ),
                },
                "summary": {
                    "type": "boolean",
                    "description": "For `show`: return compact index & counts instead of full JSON.",
                },
                "code": {
                    "type": "string",
                    "description": "Single term code for `patch_fields` (or single-code `show`/`remove`).",
                },
                "codes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of term codes for `show` or `remove`.",
                },
                "group": {
                    "type": "string",
                    "enum": list(GROUPS),
                    "description": "Target group for single-item `upsert`.",
                },
                "item": {
                    "type": "object",
                    "description": "Single term object for `upsert` (must include code, name, definition, module, etc.).",
                },
                "analysis": {
                    "type": "object",
                    "description": "Optional `analysis` block (`scope`, `competency_questions`, `modeling_decisions`) for `upsert`.",
                },
                "extraction_rules_addition": {
                    "type": "string",
                    "description": "Optional domain extraction rules addition (required for cold_start; appends to existing rules safely).",
                },
                "additions": {
                    "type": "object",
                    "description": "Batch `additions` dict keyed by entity_types / relation_types / properties / parameter_catalog for `upsert`.",
                },
                "fields": {
                    "type": "object",
                    "description": "Partial field updates for `patch_fields` (e.g. {\"name\": \"...\", \"units\": [\"°\"]}).",
                },
                "evidence": {
                    "description": "Evidence object or list of evidence objects `{code, source_id, quote, modeling_reason}` for `upsert` or `patch_fields`.",
                },
                "conflicts": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional open conflicts/questions list for `upsert`.",
                },
            },
            "required": ["description", "action"],
            "additionalProperties": False,
        },
    }


def validate_draft_tool_spec() -> dict[str, Any]:
    """Return FreeHand-compatible tool spec for host-memory deterministic draft validation (<50ms)."""
    return {
        "type": "function",
        "name": VALIDATE_DRAFT_TOOL_NAME,
        "description": (
            "Run deterministic StructuralGate (build_bundle.py + G01-G10 + G09 verbatim quote match + "
            "G12 single-module negative boundary) directly in host memory (<50ms) and write `studio_bundle/`. "
            "Call this after editing `draft.json` instead of spawning `bash` `extraction_cli.py validate`."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "description": {
                    "type": "string",
                    "description": "Concise 5-15 word summary of this validation check.",
                },
                "draft": {
                    "type": "string",
                    "description": "Relative draft path (default 'draft.json').",
                },
            },
            "required": ["description"],
            "additionalProperties": False,
        },
    }


def make_freehand_draft_edit_handler(
    *,
    agent: fh_agent.Agent,
    session_dir: Path,
    readonly_guarded: bool,
) -> Callable[[dict[str, Any], int], str]:
    """Build FreeHand handler for `draft_edit` with journal telemetry and readonly guard."""

    def _handle(args: dict[str, Any], k: int) -> str:
        t0 = time.monotonic()
        action = str(args.get("action") or "").strip()
        rc = 0
        try:
            if action == "show":
                codes = list(args.get("codes") or [])
                if args.get("code"):
                    codes.append(str(args["code"]))
                payload = draft_show(
                    session_dir,
                    codes=codes or None,
                    summary_only=bool(args.get("summary")),
                )
            elif action == "upsert":
                up_payload: dict[str, Any] = {}
                for key in ("group", "item", "analysis", "extraction_rules_addition", "additions", "evidence", "conflicts"):
                    if key in args and args[key] is not None:
                        up_payload[key] = args[key]
                payload = draft_upsert(
                    session_dir,
                    up_payload,
                    readonly_guarded=readonly_guarded,
                )
                if not payload.get("ok") and not payload.get("readonly_guarded"):
                    rc = 1
            elif action == "patch_fields":
                target_code = str(args.get("code") or "").strip()
                fields = args.get("fields") if isinstance(args.get("fields"), dict) else {}
                payload = draft_patch_fields(
                    session_dir,
                    code=target_code,
                    fields=fields,
                    evidence=args.get("evidence"),
                    readonly_guarded=readonly_guarded,
                )
                if not payload.get("ok") and not payload.get("readonly_guarded"):
                    rc = 1
            elif action == "remove":
                codes = list(args.get("codes") or [])
                if args.get("code"):
                    codes.append(str(args["code"]))
                payload = draft_remove(
                    session_dir,
                    codes=codes,
                    readonly_guarded=readonly_guarded,
                )
                if not payload.get("ok") and not payload.get("readonly_guarded"):
                    rc = 1
            else:
                payload = {"ok": False, "error": f"Unsupported draft_edit action: {action!r}"}
                rc = 1
        except Exception as exc:  # noqa: BLE001
            payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            rc = 1

        dur = time.monotonic() - t0
        outfile = agent.out_path(k)
        pretty = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        outfile.write_bytes(pretty.encode("utf-8"))
        compact = json.dumps(payload, ensure_ascii=False)
        agent.journal(
            "tool_result",
            tool=DRAFT_EDIT_TOOL_NAME,
            exit_code=rc,
            duration_s=round(dur, 3),
            chars=len(compact),
            output=str(outfile),
        )
        limit = int(agent.cfg.get("tool_output_max_chars") or 40000)
        shown = fh_agent.truncate_middle(compact, limit, str(outfile))
        return f"{shown}\n[exit {rc}, {dur:.2f}s]"

    return _handle


def make_freehand_validate_draft_handler(
    *,
    agent: fh_agent.Agent,
    session_dir: Path,
    host_vault_dir: Path,
    baseline_bundle: OntologyBundle,
    domain_manifest: LiteratureAlignmentManifest | None,
    topic_prompt: str,
    target_module_id: str,
    target_module_ids: list[str] | None = None,
    on_validate: Callable[[dict[str, Any]], None] | None = None,
) -> Callable[[dict[str, Any], int], str]:
    """Build FreeHand handler for `validate_draft` running deterministic gates directly in host memory."""

    def _handle(args: dict[str, Any], k: int) -> str:
        t0 = time.monotonic()
        draft_rel = str(args.get("draft") or "draft.json").strip() or "draft.json"
        offline_llm = RuntimeLlmConfig(online=False, mode="offline", source="native_validate_draft")
        try:
            resolve_safe_draft_path(session_dir, draft_rel)
            res = evaluate_and_review_draft(
                workspace_dir=session_dir,
                vault_dir=host_vault_dir,
                domain_manifest=domain_manifest,
                draft_rel_path=draft_rel,
                baseline_bundle=baseline_bundle,
                topic_prompt=topic_prompt,
                runtime_llm=offline_llm,
                run_llm_review=False,
                allow_auto_downgrade=True,
                include_offline_auto_review=False,
                target_module_id=target_module_id,
                target_module_ids=target_module_ids,
            )
        except ValueError as exc:
            res = {
                "ok": False,
                "passed": False,
                "overall_approved": False,
                "stage": "unsafe_path",
                "error": str(exc),
            }
        except Exception as exc:  # noqa: BLE001
            res = {
                "ok": False,
                "passed": False,
                "overall_approved": False,
                "stage": "internal_validate_error",
                "error": f"{type(exc).__name__}: {exc}",
            }

        passed = bool(res.get("overall_approved"))
        res["passed"] = passed
        rc = 0 if passed else 2
        try:
            safe_write_bytes_no_symlink(
                session_dir,
                "last_validate_result.json",
                (json.dumps(res, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
            )
        except UnsafeWorkspacePathError:
            pass
        if on_validate is not None:
            try:
                on_validate(res)
            except Exception:  # noqa: BLE001
                pass

        dur = time.monotonic() - t0
        outfile = agent.out_path(k)
        outfile.write_bytes((json.dumps(res, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        compact = json.dumps(res, ensure_ascii=False)
        agent.journal(
            "tool_result",
            tool=VALIDATE_DRAFT_TOOL_NAME,
            exit_code=rc,
            duration_s=round(dur, 3),
            chars=len(compact),
            output=str(outfile),
        )
        limit = int(agent.cfg.get("tool_output_max_chars") or 40000)
        shown = fh_agent.truncate_middle(compact, limit, str(outfile))
        return f"{shown}\n[exit {rc}, {dur:.2f}s]"

    return _handle


__all__ = [
    "DRAFT_EDIT_TOOL_NAME",
    "VALIDATE_DRAFT_TOOL_NAME",
    "draft_edit_tool_spec",
    "make_freehand_draft_edit_handler",
    "make_freehand_validate_draft_handler",
    "validate_draft_tool_spec",
]
