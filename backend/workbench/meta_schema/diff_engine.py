"""Diff computation (subgraph_upsert / full_snapshot) and 3-way gated patch rebase (ADR 0006)."""

from __future__ import annotations

from typing import Any

from workbench.meta_schema.converter import compute_canonical_sha256
from workbench.meta_schema.models import (
    BaseOntologyTerm,
    EntityType,
    OntologyBundle,
    OntologyPatch,
    ParameterDef,
    PatchEntry,
    PropertyDef,
    RebaseConflict,
    RebaseResult,
    RelationType,
    SourceRecord,
    TermKind,
    TopicDraftBundle,
    default_project_iri,
)
from workbench.meta_schema.structural_gate import evaluate_structural_gate, iter_bundle_terms

_COLLECTION_SPECS: list[tuple[TermKind, tuple[str, ...], type[BaseOntologyTerm], str]] = [
    ("entity", ("entity_types", "entity", "entities"), EntityType, "entity_types"),
    ("relation", ("relation_types", "relation", "relations"), RelationType, "relation_types"),
    ("attribute", ("properties", "attribute", "attributes"), PropertyDef, "properties"),
    ("parameter", ("parameter_catalog", "parameter", "parameters"), ParameterDef, "parameter_catalog"),
]


def _normalize_raw_term(kind: TermKind, raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize raw upsert dict keys (supporting both kg-ontology-1 and HTML row aliases)."""
    data = dict(raw)
    if "name" not in data and "label" in data:
        data["name"] = data.pop("label")
    if "definition" not in data and "project_definition" in data:
        data["definition"] = data.pop("project_definition")
    if "audit_status" not in data and "status" in data:
        data["audit_status"] = data.pop("status")
    if kind == "entity" and "parent" not in data and "local_parent" in data:
        data["parent"] = data.pop("local_parent")
    if kind == "relation":
        if "source" not in data and "allowed_source_classes" in data:
            data["source"] = data.pop("allowed_source_classes")
        if "target" not in data and "allowed_target_classes" in data:
            data["target"] = data.pop("allowed_target_classes")
    if kind in ("attribute", "parameter") and "owners" not in data and "owner_classes" in data:
        data["owners"] = data.pop("owner_classes")
    if kind == "attribute" and "datatype" not in data and "datatype_or_vocabulary" in data:
        data["datatype"] = data.pop("datatype_or_vocabulary")
    # Drop known HTML-only extra keys so Pydantic validation stays clean
    for extra in (
        "kind",
        "id",
        "local_parent",
        "allowed_source_classes",
        "allowed_target_classes",
        "owner_classes",
        "datatype_or_vocabulary",
        "label",
        "project_definition",
        "status",
    ):
        if extra == "id" and "display_id" not in data and data.get("id") is not None:
            data["display_id"] = str(data["id"])
        data.pop(extra, None)
    return data


def _find_term_in_bundle(
    bundle: OntologyBundle, code: str
) -> tuple[TermKind, list[Any], int, BaseOntologyTerm] | None:
    for kind, _aliases, _cls, attr_name in _COLLECTION_SPECS:
        collection: list[Any] = getattr(bundle, attr_name)
        for idx, term in enumerate(collection):
            if term.code == code:
                return kind, collection, idx, term
    return None


def compute_patch(
    baseline: OntologyBundle,
    draft: TopicDraftBundle,
    *,
    major_rebuild: bool = False,
) -> tuple[OntologyPatch, OntologyBundle]:
    """Compute an OntologyPatch and merged OntologyBundle from baseline + TopicDraftBundle."""
    merged = baseline.model_copy(deep=True)
    entries: list[PatchEntry] = []
    upserted_codes: set[str] = set()
    upserted_keys: set[tuple[TermKind, str]] = set()

    for kind, aliases, model_cls, attr_name in _COLLECTION_SPECS:
        target_list: list[Any] = getattr(merged, attr_name)
        raw_items: list[dict[str, Any]] = []
        for alias in aliases:
            if alias in draft.upserts and draft.upserts[alias]:
                raw_items.extend(draft.upserts[alias])

        for raw_item in raw_items:
            normalized = _normalize_raw_term(kind, raw_item)
            code = str(normalized["code"])
            upserted_codes.add(code)
            upserted_keys.add((kind, code))

            existing_idx: int | None = None
            for idx, item in enumerate(target_list):
                if item.code == code:
                    existing_idx = idx
                    break

            if existing_idx is not None:
                before_term = target_list[existing_idx]
                before_dict = before_term.model_dump()
                merged_dict = {**before_dict, **normalized}
                updated_term = model_cls.model_validate(merged_dict)
                after_dict = updated_term.model_dump()
                changed_fields = [
                    k for k in after_dict if before_dict.get(k) != after_dict.get(k)
                ]
                if changed_fields:
                    target_list[existing_idx] = updated_term
                    entries.append(
                        PatchEntry(
                            kind=kind,
                            op="modify",
                            code=code,
                            before=before_dict,
                            after=after_dict,
                            changed_fields=changed_fields,
                        )
                    )
            else:
                if not str(normalized.get("iri") or "").strip():
                    normalized["iri"] = default_project_iri(baseline.domain_name, code)
                new_term = model_cls.model_validate(normalized)
                after_dict = new_term.model_dump()
                target_list.append(new_term)
                entries.append(
                    PatchEntry(
                        kind=kind,
                        op="add",
                        code=code,
                        before=None,
                        after=after_dict,
                        changed_fields=sorted(after_dict.keys()),
                    )
                )

    explicitly_deprecated_codes: set[str] = set()
    for dep in draft.deprecate:
        code = dep.get("code")
        if not code:
            continue
        explicitly_deprecated_codes.add(code)
        found = _find_term_in_bundle(merged, code)
        if found is None:
            continue
        kind, collection, idx, term = found
        before_dict = term.model_dump()
        updated = term.model_copy(deep=True)
        updated.lifecycle_status = "deprecated"
        if "replaced_by" in dep:
            updated.replaced_by = dep.get("replaced_by")
        after_dict = updated.model_dump()
        changed_fields = [k for k in after_dict if before_dict.get(k) != after_dict.get(k)]
        if changed_fields or before_dict.get("lifecycle_status") != "deprecated":
            collection[idx] = updated
            entries.append(
                PatchEntry(
                    kind=kind,
                    op="deprecate",
                    code=code,
                    before=before_dict,
                    after=after_dict,
                    changed_fields=changed_fields or ["lifecycle_status"],
                )
            )

    explicit_delete_set = set(draft.explicit_deletes)
    for del_code in draft.explicit_deletes:
        while True:
            found = _find_term_in_bundle(merged, del_code)
            if found is None:
                break
            kind, collection, idx, term = found
            before_dict = term.model_dump()
            del collection[idx]
            entries.append(
                PatchEntry(
                    kind=kind,
                    op="delete",
                    code=del_code,
                    before=before_dict,
                    after=None,
                    changed_fields=[],
                )
            )

    pending_deprecations: list[str] = []
    unmatched_baseline_codes: list[str] = []
    if draft.import_mode == "full_snapshot":
        for kind, baseline_term in iter_bundle_terms(baseline):
            code = baseline_term.code
            if major_rebuild:
                if (kind, code) in upserted_keys or code in explicit_delete_set:
                    continue
                for col_kind, _aliases, _cls, attr_name in _COLLECTION_SPECS:
                    if col_kind != kind:
                        continue
                    collection: list[Any] = getattr(merged, attr_name)
                    for idx, item in enumerate(collection):
                        if item.code == code:
                            before_dict = item.model_dump()
                            del collection[idx]
                            entries.append(
                                PatchEntry(
                                    kind=kind,
                                    op="delete",
                                    code=code,
                                    before=before_dict,
                                    after=None,
                                    changed_fields=[],
                                )
                            )
                            break
                continue
            if baseline_term.lifecycle_status == "deprecated":
                continue
            if (
                code in upserted_codes
                or code in explicitly_deprecated_codes
                or code in explicit_delete_set
            ):
                continue
            found = _find_term_in_bundle(merged, code)
            if found is None:
                continue
            _k, collection, idx, term = found
            if term.lifecycle_status == "deprecated":
                continue
            unmatched_baseline_codes.append(code)
            decision = draft.deprecation_decisions.get(code)
            if decision == "retain":
                # Domain Owner explicitly chose to keep this baseline term active
                continue
            before_dict = term.model_dump()
            updated = term.model_copy(deep=True)
            updated.lifecycle_status = "deprecated"
            after_dict = updated.model_dump()
            collection[idx] = updated
            if decision != "deprecate":
                # Unconfirmed item remains in pending_deprecations until owner decides
                pending_deprecations.append(code)
            entries.append(
                PatchEntry(
                    kind=kind,
                    op="deprecate",
                    code=code,
                    before=before_dict,
                    after=after_dict,
                    changed_fields=["lifecycle_status"],
                )
            )

    # Merge sources deduplicated by id
    added_sources: list[SourceRecord] = []
    source_idx_by_id = {src.id: idx for idx, src in enumerate(merged.sources)}
    for draft_src in draft.sources:
        if draft_src.id in source_idx_by_id:
            idx = source_idx_by_id[draft_src.id]
            if merged.sources[idx].model_dump() != draft_src.model_dump():
                merged.sources[idx] = draft_src.model_copy(deep=True)
                added_sources.append(draft_src.model_copy(deep=True))
        else:
            source_idx_by_id[draft_src.id] = len(merged.sources)
            merged.sources.append(draft_src.model_copy(deep=True))
            added_sources.append(draft_src.model_copy(deep=True))

    updated_domain_rules: str | None = None
    if draft.domain_rules is not None and draft.domain_rules != baseline.domain_rules:
        merged.domain_rules = draft.domain_rules
        updated_domain_rules = draft.domain_rules

    if entries or added_sources or updated_domain_rules is not None:
        merged.sha256 = compute_canonical_sha256(merged.model_dump(exclude={"sha256"}))
    else:
        merged.sha256 = baseline.sha256

    patch = OntologyPatch(
        domain_id=baseline.domain_id,
        baseline_version=baseline.version,
        import_mode=draft.import_mode,
        entries=entries,
        added_sources=added_sources,
        updated_domain_rules=updated_domain_rules,
        pending_deprecations=pending_deprecations,
        unmatched_baseline_codes=unmatched_baseline_codes,
    )
    return patch, merged


def _extract_term_references(kind: TermKind, term_dict: dict[str, Any]) -> set[str]:
    refs: set[str] = set()
    if kind == "entity":
        if term_dict.get("parent"):
            refs.add(str(term_dict["parent"]))
    elif kind == "relation":
        refs.update(str(x) for x in (term_dict.get("source") or []))
        refs.update(str(x) for x in (term_dict.get("target") or []))
    elif kind in ("attribute", "parameter"):
        refs.update(str(x) for x in (term_dict.get("owners") or []))
    if term_dict.get("replaced_by"):
        refs.add(str(term_dict["replaced_by"]))
    return refs


def rebase_draft(
    old_baseline: OntologyBundle,
    new_head: OntologyBundle,
    draft: TopicDraftBundle,
    historical_codes: dict[str, tuple[str, str]] | None = None,
    *,
    literature_manifest: Any = None,
    parsed_docs: Any = None,
) -> RebaseResult:
    """3-way rebase a TopicDraftBundle from old_baseline onto new_head, running StructuralGate."""
    old_map = {term.code: (kind, term.model_dump()) for kind, term in iter_bundle_terms(old_baseline)}
    head_map = {term.code: (kind, term.model_dump()) for kind, term in iter_bundle_terms(new_head)}

    head_added: set[str] = set(head_map.keys()) - set(old_map.keys())
    head_deleted: set[str] = set(old_map.keys()) - set(head_map.keys())
    head_deprecated: set[str] = set()
    head_changed_fields: dict[str, set[str]] = {}
    head_touched_refs: dict[str, set[str]] = {}

    for code, (h_kind, h_dict) in head_map.items():
        if code in old_map:
            o_kind, o_dict = old_map[code]
            if o_kind != h_kind:
                head_changed_fields[code] = {"kind"}
            else:
                changed = {k for k in h_dict if o_dict.get(k) != h_dict.get(k)}
                if changed:
                    head_changed_fields[code] = changed
                    head_touched_refs[code] = _extract_term_references(h_kind, h_dict)
                if o_dict.get("lifecycle_status") != "deprecated" and h_dict.get("lifecycle_status") == "deprecated":
                    head_deprecated.add(code)
        else:
            head_touched_refs[code] = _extract_term_references(h_kind, h_dict)

    draft_patch, _ = compute_patch(old_baseline, draft)
    draft_added: set[str] = set()
    draft_deleted: set[str] = set()
    draft_deprecated: set[str] = set()
    draft_changed_fields: dict[str, set[str]] = {}
    draft_after_by_code: dict[str, tuple[TermKind, dict[str, Any]]] = {}
    draft_touched_refs: dict[str, set[str]] = {}

    for entry in draft_patch.entries:
        if entry.op == "add":
            draft_added.add(entry.code)
            if entry.after is not None:
                draft_after_by_code[entry.code] = (entry.kind, entry.after)
                draft_touched_refs[entry.code] = _extract_term_references(entry.kind, entry.after)
        elif entry.op == "modify":
            draft_changed_fields.setdefault(entry.code, set()).update(entry.changed_fields)
            if entry.after is not None:
                draft_after_by_code[entry.code] = (entry.kind, entry.after)
                draft_touched_refs[entry.code] = _extract_term_references(entry.kind, entry.after)
        elif entry.op == "deprecate":
            draft_deprecated.add(entry.code)
            draft_changed_fields.setdefault(entry.code, set()).update(entry.changed_fields or ["lifecycle_status"])
            if entry.after is not None:
                draft_after_by_code[entry.code] = (entry.kind, entry.after)
                draft_touched_refs[entry.code] = _extract_term_references(entry.kind, entry.after)
        elif entry.op == "delete":
            draft_deleted.add(entry.code)

    conflicts: list[RebaseConflict] = []

    # 1. Both sides added the same code differently
    for code in sorted(head_added & draft_added):
        h_kind, h_dict = head_map[code]
        d_kind, d_dict = draft_after_by_code[code]
        if h_kind != d_kind:
            conflicts.append(
                RebaseConflict(
                    code=code,
                    field="kind",
                    base_value=None,
                    head_value=h_kind,
                    draft_value=d_kind,
                    reason="Both HEAD and draft added the same code with different kinds.",
                )
            )
        elif h_dict != d_dict:
            for field in sorted(set(h_dict.keys()) | set(d_dict.keys())):
                if h_dict.get(field) != d_dict.get(field):
                    conflicts.append(
                        RebaseConflict(
                            code=code,
                            field=field,
                            base_value=None,
                            head_value=h_dict.get(field),
                            draft_value=d_dict.get(field),
                            reason="Both HEAD and draft added the same code with differing field values.",
                        )
                    )

    # 2. Same (code, field) modified differently on existing codes
    for code in sorted(set(head_changed_fields.keys()) & set(draft_changed_fields.keys())):
        o_kind, o_dict = old_map[code]
        h_kind, h_dict = head_map[code]
        d_kind, d_dict = draft_after_by_code.get(code, (o_kind, o_dict))
        if h_kind != d_kind:
            conflicts.append(
                RebaseConflict(
                    code=code,
                    field="kind",
                    base_value=o_kind,
                    head_value=h_kind,
                    draft_value=d_kind,
                    reason="Semantic kind conflict during rebase.",
                )
            )
            continue
        overlap_fields = head_changed_fields[code] & draft_changed_fields[code]
        for field in sorted(overlap_fields):
            if h_dict.get(field) != d_dict.get(field):
                conflicts.append(
                    RebaseConflict(
                        code=code,
                        field=field,
                        base_value=o_dict.get(field),
                        head_value=h_dict.get(field),
                        draft_value=d_dict.get(field),
                        reason="Both HEAD and draft modified the same field to different values.",
                    )
                )

    # 3. Deprecation / deletion vs modification or reference by the other side
    head_retired = head_deprecated | head_deleted
    draft_retired = draft_deprecated | draft_deleted

    for code in sorted(head_retired):
        if code in draft_changed_fields or code in draft_retired:
            # Modifying a term that HEAD deprecated or deleted (or deleting/deprecating differently)
            if code in head_deleted and code in draft_deleted:
                continue
            if code in head_deprecated and code in draft_deprecated and not (draft_changed_fields.get(code, set()) - {"lifecycle_status"}):
                # Same deprecation unless replaced_by differs (already checked in overlap_fields)
                continue
            conflicts.append(
                RebaseConflict(
                    code=code,
                    field="lifecycle_status",
                    base_value=old_map[code][1].get("lifecycle_status") if code in old_map else None,
                    head_value="deleted" if code in head_deleted else "deprecated",
                    draft_value="modified",
                    reason="HEAD deprecated or deleted a code that the draft modifies.",
                )
            )
        for referrer, refs in draft_touched_refs.items():
            if code in refs:
                conflicts.append(
                    RebaseConflict(
                        code=referrer,
                        field="references",
                        base_value=None,
                        head_value=f"{code} is {'deleted' if code in head_deleted else 'deprecated'}",
                        draft_value=code,
                        reason=f"Draft term '{referrer}' references '{code}' which was deprecated/deleted in HEAD.",
                    )
                )

    for code in sorted(draft_retired):
        if code in head_changed_fields:
            conflicts.append(
                RebaseConflict(
                    code=code,
                    field="lifecycle_status",
                    base_value=old_map[code][1].get("lifecycle_status") if code in old_map else None,
                    head_value="modified",
                    draft_value="deleted" if code in draft_deleted else "deprecated",
                    reason="Draft deprecated or deleted a code that HEAD modified.",
                )
            )
        for referrer, refs in head_touched_refs.items():
            if code in refs:
                conflicts.append(
                    RebaseConflict(
                        code=referrer,
                        field="references",
                        base_value=None,
                        head_value=code,
                        draft_value=f"{code} is {'deleted' if code in draft_deleted else 'deprecated'}",
                        reason=f"HEAD term '{referrer}' references '{code}' which draft deprecates/deletes.",
                    )
                )

    # 4. domain_rules 3-way conflict
    if (
        draft.domain_rules is not None
        and draft.domain_rules != old_baseline.domain_rules
        and new_head.domain_rules != old_baseline.domain_rules
        and draft.domain_rules != new_head.domain_rules
    ):
        conflicts.append(
            RebaseConflict(
                code="__domain__",
                field="domain_rules",
                base_value=old_baseline.domain_rules,
                head_value=new_head.domain_rules,
                draft_value=draft.domain_rules,
                reason="Both HEAD and draft modified domain_rules differently.",
            )
        )

    if conflicts:
        return RebaseResult(success=False, conflicts=conflicts)

    updated_draft = draft.model_copy(deep=True)
    updated_draft.baseline_version = new_head.version
    updated_draft.baseline_sha256 = new_head.sha256

    rebased_patch, rebased_merged = compute_patch(new_head, updated_draft)
    gate_report = evaluate_structural_gate(
        new_head,
        rebased_patch,
        rebased_merged,
        historical_codes=historical_codes,
        package_codes=updated_draft.declared_upserted_codes(),
        modeling_notes=updated_draft.modeling_notes,
        literature_manifest=literature_manifest,
        parsed_docs=parsed_docs,
    )
    touched_codes = {e.code for e in rebased_patch.entries if e.op in ("add", "modify")}
    synced_draft = sync_gate_mutations_to_draft(updated_draft, rebased_merged, touched_codes)
    if synced_draft is not updated_draft:
        updated_draft = synced_draft
        rebased_patch, rebased_merged = compute_patch(new_head, updated_draft)

    return RebaseResult(
        success=True,
        conflicts=[],
        updated_draft=updated_draft,
        patch=rebased_patch,
        merged_bundle=rebased_merged,
        gate_report=gate_report,
    )


def sync_gate_mutations_to_draft(
    draft: TopicDraftBundle,
    merged: OntologyBundle,
    touched_codes: set[str],
) -> TopicDraftBundle:
    """Persist gate-applied auto-downgrades, default IRIs, and G09 back-filled locations into draft.upserts."""
    if not touched_codes or not draft.upserts:
        return draft
    merged_by_code: dict[str, BaseOntologyTerm] = {}
    for collection in (
        merged.entity_types,
        merged.relation_types,
        merged.properties,
        merged.parameter_catalog,
    ):
        for term in collection:
            merged_by_code[term.code] = term

    new_upserts: dict[str, list[dict[str, Any]]] = {}
    mutated = False
    for group_key, items in draft.upserts.items():
        updated_items: list[dict[str, Any]] = []
        for raw_item in items:
            code = str(raw_item.get("code") or "")
            if code in touched_codes and code in merged_by_code:
                term_obj = merged_by_code[code]
                item_copy = dict(raw_item)
                if term_obj.iri and item_copy.get("iri") != term_obj.iri:
                    item_copy["iri"] = term_obj.iri
                    mutated = True
                if (
                    item_copy.get("adoption_status") != term_obj.adoption_status
                    and term_obj.adoption_status
                ):
                    item_copy["adoption_status"] = term_obj.adoption_status
                    mutated = True
                if (
                    item_copy.get("audit_status") != term_obj.audit_status
                    and term_obj.audit_status
                ):
                    item_copy["audit_status"] = term_obj.audit_status
                    mutated = True
                if term_obj.evidence:
                    dumped_evs = [ev.model_dump(mode="json") for ev in term_obj.evidence]
                    if item_copy.get("evidence") != dumped_evs:
                        item_copy["evidence"] = dumped_evs
                        mutated = True
                updated_items.append(item_copy)
            else:
                updated_items.append(raw_item)
        new_upserts[group_key] = updated_items
    if not mutated:
        return draft
    return draft.model_copy(update={"upserts": new_upserts})
