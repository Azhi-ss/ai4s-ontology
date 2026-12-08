"""Generic prompt assembler reading domain rules and baseline schema from the data repo."""

from __future__ import annotations

from workbench.meta_schema.models import OntologyBundle
from workbench.plugin_host.contract import TopicSpec


def assemble_extraction_prompt(
    bundle: OntologyBundle,
    domain_rules: str,
    topic_spec: TopicSpec | None = None,
) -> str:
    """Assemble a domain-agnostic extraction prompt from bundle schema and domain_rules."""
    entity_lines = [
        f"- {e.code} | {e.name}"
        + (f" (parent={e.parent})" if e.parent else " (root)")
        + (f" [module={e.module}]" if e.module else "")
        for e in bundle.entity_types
        if e.lifecycle_status != "deprecated"
    ]
    relation_lines = [
        f"- {r.code} | {r.name}: [{', '.join(r.source)}] -> [{', '.join(r.target)}]"
        for r in bundle.relation_types
        if r.lifecycle_status != "deprecated"
    ]
    param_lines = [
        f"- {p.code} | {p.name} (units={p.units}, owners={p.owners})"
        for p in bundle.parameter_catalog
        if p.lifecycle_status != "deprecated"
    ]
    source_lines = [
        f"- {s.id}: {s.name}" + (f" (DOI: {s.doi})" if s.doi else "")
        for s in bundle.sources
    ]

    topic_block = ""
    if topic_spec is not None:
        topic_block = (
            f"## Topic Task\n"
            f"- topic_id: {topic_spec.topic_id}\n"
            f"- title: {topic_spec.title}\n"
            f"- description: {topic_spec.description}\n"
            f"- import_mode: {topic_spec.import_mode}\n\n"
        )

    rules_text = domain_rules.strip() or bundle.domain_rules.strip() or "(No extra domain rules registered)"

    sections = [
        f"# Ontology Extraction Prompt ({bundle.domain_name} / {bundle.domain_id} @ {bundle.version})",
        topic_block,
        "## Output Contract",
        "- Emit a TopicDraftBundle JSON locked to the baseline_version above.",
        "- Reuse existing published `code` and `iri` values without changing semantic kind.",
        "- Attach verbatim `evidence` (`source_id`, `location`, `quote`) for formal terms.",
        "",
        "## Domain Extraction Rules (from Data Repository)",
        rules_text,
        "",
        f"## Baseline Entity Types ({len(entity_lines)})",
        "\n".join(entity_lines),
        "",
        f"## Baseline Relation Types ({len(relation_lines)})",
        "\n".join(relation_lines),
        "",
        f"## Baseline Parameter Catalog ({len(param_lines)})",
        "\n".join(param_lines),
        "",
        f"## Registered Sources ({len(source_lines)})",
        "\n".join(source_lines),
    ]
    return "\n".join(sections).strip() + "\n"
