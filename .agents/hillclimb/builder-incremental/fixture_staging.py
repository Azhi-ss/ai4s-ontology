"""Isolated `/tmp` workspace fixture staging and safe file I/O helpers for Builder eval runs."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from workbench.config import DEFAULT_DATA_DIR
from workbench.extraction.builder_commands import (
    build_builder_workspace_context,
    compute_draft_state_sha256,
)
from workbench.extraction.session_store import (
    append_extraction_session_message,
    create_extraction_session_record,
    get_extraction_session_dirs,
    update_extraction_session_record,
)
from workbench.governance.store import read_literature_manifest, read_release_bundle
from workbench.meta_schema.models import LiteratureAlignmentManifest, OntologyBundle
from workbench.plugin_host.bundle_importer import build_empty_baseline_bundle
from workbench.qa_engine.llm_config import save_workbench_llm_config

NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_FILE_LOCK = threading.Lock()


def resolve_eval_data_root() -> Path:
    """Resolve the read-only ontology data repository dynamically without hardcoding user paths."""
    for env_key in ("ONTOLOGY_DATA_DIR", "AI4S_ONTOLOGY_DATA_DIR"):
        raw = (os.environ.get(env_key) or "").strip()
        if raw:
            p = Path(raw).expanduser()
            if p.is_dir():
                return p
    for cand in (
        DEFAULT_DATA_DIR,
        Path.home() / "Projects" / "ai4s-ontology-data",
        Path.home() / "Projects" / "ontology-workbench-data",
    ):
        if cand.is_dir():
            return cand
    return DEFAULT_DATA_DIR


def path_safe_id(raw_id: Any) -> str:
    raw = str(raw_id)
    cleaned = re.sub(r"[^\w.-]", "_", raw)
    if cleaned == raw and len(raw) <= 129 and raw not in {".", ".."}:
        return raw
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
    return f"{cleaned[:120]}-{digest}"


def write_no_follow(flow_real_root: Path, path: Path, text: str) -> None:
    if path.parent.is_symlink() or (path.exists() and path.is_symlink()):
        raise ValueError(f"Refusing to write through symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.parent.resolve().is_relative_to(flow_real_root):
        raise ValueError(f"Refusing operation outside flow root: {path.parent}")
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | NOFOLLOW, 0o644)
    try:
        st = os.fstat(fd)
        if st.st_nlink > 1:
            raise ValueError(f"Refusing hard-linked write: {path}")
        os.ftruncate(fd, 0)
        data = text.encode("utf-8")
        off = 0
        while off < len(data):
            w = os.write(fd, data[off:])
            if w <= 0:
                raise OSError(f"Short write on {path}")
            off += w
    finally:
        os.close(fd)


def append_jsonl(flow_real_root: Path, path: Path, row: dict[str, Any]) -> None:
    line = json.dumps(row, ensure_ascii=False) + "\n"
    with _FILE_LOCK:
        if path.parent.is_symlink() or (path.exists() and path.is_symlink()):
            raise ValueError(f"Refusing symlink append: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.parent.resolve().is_relative_to(flow_real_root):
            raise ValueError(f"Refusing append outside flow root: {path.parent}")
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND | NOFOLLOW, 0o644)
        try:
            st = os.fstat(fd)
            if st.st_nlink > 1:
                raise ValueError(f"Refusing hard-linked append: {path}")
            os.write(fd, line.encode("utf-8"))
        finally:
            os.close(fd)


def models_compatible(requested: str | None, served: str | None) -> bool:
    if not requested or not served:
        return False
    req = requested.split(":", 1)[-1].strip().lower()
    srv = served.strip().lower()
    if req == srv:
        return True
    base = re.sub(r"(-latest|-0)$", "", req)
    for cand in {base, base.replace(".", "-")}:
        if srv == cand:
            return True
        if srv.startswith(cand):
            rest = srv[len(cand) :]
            if re.match(r"^[-@](?:\d{6}|\d{8}|\d{4}-\d{2}-\d{2}|\d{4})$", rest):
                return True
    for sep in ("-", "@"):
        if srv.startswith(req + sep) or srv.startswith(req.replace(".", "-") + sep):
            return True
    return False


def read_draft_json_safe(session_dir: Path) -> dict[str, Any] | None:
    p = session_dir / "draft.json"
    if not p.is_file():
        return None
    try:
        obj = json.loads(p.read_text(encoding="utf-8-sig"))
        return obj if isinstance(obj, dict) else None
    except Exception:  # noqa: BLE001
        return None


def stage_isolated_fixture(
    case: dict[str, Any],
    *,
    model_spec: str | None,
    data_src_root: Path | None = None,
) -> tuple[Path, Path, Path, str, OntologyBundle, LiteratureAlignmentManifest]:
    """Create a completely disposable `/tmp` data_dir + corpus_dir + SQLite session for one (case, rep)."""
    src_root = data_src_root or resolve_eval_data_root()
    tmp_root = Path(tempfile.mkdtemp(prefix=f"bld-eval-{case['id'][:18]}-"))
    data_dir = tmp_root / "data"
    corpus_dir = tmp_root / "corpus"
    data_dir.mkdir(parents=True, exist_ok=True)
    corpus_dir.mkdir(parents=True, exist_ok=True)

    did = str(case["domain_id"])
    dname = str(case["domain_name"])
    bver = str(case["baseline_version"])
    mode = str(case["mode"])
    t_mod = str(case["target_module_id"])

    src_reg = src_root / "registry.json"
    if src_reg.is_file():
        shutil.copyfile(src_reg, data_dir / "registry.json")

    src_dom = src_root / "domains" / did
    dst_dom = data_dir / "domains" / did
    dst_dom.mkdir(parents=True, exist_ok=True)
    for meta_fname in ("domain.json", "meta.json", ".cold-start-baseline.json"):
        if (src_dom / meta_fname).is_file():
            shutil.copyfile(src_dom / meta_fname, dst_dom / meta_fname)
    if mode != "cold_start" and bver:
        shutil.copytree(src_dom / "releases" / bver, dst_dom / "releases" / bver)
        baseline_bundle = read_release_bundle(data_dir, did, bver)
    else:
        baseline_bundle = build_empty_baseline_bundle(did, dname, "0.0.0")

    src_manifest = read_literature_manifest(src_root, did)
    assert src_manifest is not None, f"Missing source manifest for {did}"
    by_sid = src_manifest.entry_by_source_id_map()
    (dst_dom / "parsed").mkdir(parents=True, exist_ok=True)

    dom_entries = []
    for sid in case["papers"]:
        ent = by_sid[sid]
        src_md = src_root / str(ent.parsed_rel_path or "")
        dst_md_rel = f"domains/{did}/parsed/{sid}.md"
        (data_dir / dst_md_rel).write_bytes(src_md.read_bytes())
        dom_entries.append(ent.model_copy(update={"parsed_rel_path": dst_md_rel}))

    subset_dom_manifest = LiteratureAlignmentManifest(
        domain_id=did,
        baseline_version=bver,
        generated_at="2026-12-26T00:00:00Z",
        summary={"included": len(dom_entries), "excluded_pending_review": 0, "unaligned": 0, "unreadable_scan": 0},
        entries=dom_entries,
    )
    (dst_dom / "literature-manifest.json").write_text(
        json.dumps(subset_dom_manifest.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    if model_spec and ":" in model_spec:
        pid, mid = model_spec.split(":", 1)
        save_workbench_llm_config(data_dir, {"mode": "pi_candidate", "provider_id": pid.strip(), "model": mid.strip()})

    sess = create_extraction_session_record(
        data_dir,
        mode=mode,
        domain_id=did,
        domain_name=dname,
        baseline_version=bver,
        title=f"Eval {case['id']}",
        created_by="eval-runner",
        target_locked=True,
        target_module_id=t_mod,
    )
    sid_session = str(sess["session_id"])
    dirs = get_extraction_session_dirs(data_dir, sid_session)
    session_dir = dirs["session_dir"]
    host_vault_dir = dirs["host_vault_dir"]

    ws_entries, materials, candidates = [], [], []
    for ent in dom_entries:
        md_bytes = (data_dir / str(ent.parsed_rel_path)).read_bytes()
        for root_d in (session_dir, host_vault_dir):
            (root_d / "papers" / f"{ent.source_id}.md").write_bytes(md_bytes)
            (root_d / "sources" / f"{ent.source_id}.md").write_bytes(md_bytes)
        ws_entries.append(ent.model_copy(update={"parsed_rel_path": f"papers/{ent.source_id}.md"}))
        materials.append(
            {
                "source_id": ent.source_id,
                "title": ent.title,
                "doi": ent.doi,
                "format": "xml",
                "block_count": md_bytes.decode("utf-8", errors="replace").count("[¶"),
                "has_pdf": False,
                "readable": True,
                "origin": "uploaded",
                "status_label": "预挂载离线全文",
            }
        )
        candidates.append(
            {
                "candidate_id": f"up_{ent.source_id.lower()}",
                "source_kind": "uploaded",
                "source_id": ent.source_id,
                "title": ent.title,
                "doi": ent.doi,
                "is_oa_fulltext": True,
                "selected": True,
                "relevance_reason": "离线评测预挂载代表性文献",
            }
        )

    ws_manifest = LiteratureAlignmentManifest(
        domain_id=did,
        baseline_version=bver,
        generated_at="2026-12-26T00:00:00Z",
        summary={"included": len(ws_entries), "excluded_pending_review": 0, "unaligned": 0, "unreadable_scan": 0},
        entries=ws_entries,
    )
    man_text = json.dumps(ws_manifest.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"
    (session_dir / "literature-manifest.json").write_text(man_text, encoding="utf-8")
    (host_vault_dir / "literature-manifest.json").write_text(man_text, encoding="utf-8")

    sess_updates: dict[str, Any] = {
        "candidate_papers": candidates,
        "materials": materials,
        "topic_summary": str(case["prompt"])[:80],
    }

    init_draft = case.get("initial_draft")
    if isinstance(init_draft, dict):
        (session_dir / "draft.json").write_bytes((json.dumps(init_draft, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        rules_str = str(init_draft.get("extraction_rules_addition") or baseline_bundle.domain_rules or "").strip()
        if rules_str:
            (session_dir / "domain-rules.txt").write_text(rules_str + "\n", encoding="utf-8")
        state_dir = session_dir / ".state"
        state_dir.mkdir(parents=True, exist_ok=True)
        synced_sha = compute_draft_state_sha256(session_dir)
        if synced_sha:
            (state_dir / "synced_draft.sha256").write_text(synced_sha + "\n", encoding="utf-8")
        sess_updates.update(
            {
                "status": "draft_ready",
                "stage": "draft_ready",
                "stage_label": "草稿就绪（可继续精修或提交）",
                "private_draft": {
                    "draft": init_draft,
                    "added_count": sum(
                        len((init_draft.get("additions") or {}).get(g) or [])
                        for g in ("entity_types", "relation_types", "properties", "parameter_catalog")
                    ),
                },
            }
        )
    update_extraction_session_record(data_dir, sid_session, sess_updates)

    prior_msgs = case.get("prior_messages") or []
    if prior_msgs:
        ctx_block = build_builder_workspace_context(
            mode=mode, domain_id=did, domain_name=dname, baseline_version=bver, target_module_id=t_mod
        )
        tr_items: list[dict[str, Any]] = []
        for idx, pm in enumerate(prior_msgs):
            append_extraction_session_message(
                data_dir, sid_session, role=str(pm["role"]), turn_kind=str(pm.get("turn_kind") or pm["role"]), content=str(pm["content"])
            )
            c_txt = f"{ctx_block}\n\n{pm['content']}" if idx == 0 and pm["role"] == "user" else str(pm["content"])
            tr_items.append({"role": str(pm["role"]), "content": c_txt})

        state_dir = session_dir / ".state"
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / "harness_v2").write_text("v2\n", encoding="utf-8")
        tr_raw = (json.dumps({"items": tr_items}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        (session_dir / "transcript.json").write_bytes(tr_raw)
        (state_dir / "transcript.last_good.json").write_bytes(tr_raw)
        seed_meta = {
            "turn": 1, "t0": time.time(), "status": "idle", "finish_summary": None,
            "model_calls": 1, "input_tokens": 0, "cached_tokens": 0, "cache_write_tokens": 0,
            "output_tokens": 0, "reasoning_tokens": 0, "cost_usd": 0.0, "last_context_tokens": 0,
            "model_latency_s": 0.0, "throttle_waits": 0, "throttle_wait_s": 0.0, "tool_calls": 0,
            "bash_calls": 0, "patches": 0, "images": 0, "restarts": 0, "crashes": 0,
            "transcript_edits": 0, "config_reloads": 0, "prompt_reloads": 0,
            "transcript_sha": hashlib.sha256(tr_raw).hexdigest(),
            "provider": "openai-chat", "transcript_edit_pending": False,
        }
        (state_dir / "meta.json").write_text(json.dumps(seed_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return tmp_root, data_dir, corpus_dir, sid_session, baseline_bundle, ws_manifest
