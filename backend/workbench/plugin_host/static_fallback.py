"""Static fallback asset builder for the LFP V0.1 demo TopicDraftBundle."""

from __future__ import annotations

import json
from pathlib import Path

from workbench.actor import ActorContext
from workbench.governance.store import utc_now_iso
from workbench.meta_schema.models import (
    OntologyBundle,
    TextToGraphSample,
    TopicDraftBundle,
)


def build_lfp_v01_demo_draft(
    baseline: OntologyBundle,
    samples_json_path: Path,
    actor: ActorContext,
) -> TopicDraftBundle:
    """Build the LFP V0.1 demo TopicDraftBundle with real text-to-graph samples and particle hierarchy refinement."""
    text_samples: list[TextToGraphSample] = []
    if samples_json_path.exists():
        raw = json.loads(samples_json_path.read_text(encoding="utf-8"))
        for item in raw.get("samples", []):
            text_samples.append(TextToGraphSample.model_validate(item))

    # Preserve exact original definitions/IRIs/evidence while adding a particle-scale grouping node
    by_code = {e.code: e for e in baseline.entity_types}
    primary = by_code.get("Ef53cd7b679")
    secondary = by_code.get("E22202c2ee4")

    entity_upserts: list[dict[str, object]] = [
        {
            "code": "Eparticle0001",
            "name": "颗粒形态单元",
            "definition": "按团聚尺度与结构层级区分粉体材料内部颗粒形态的中间概念类，避免一次/二次颗粒与宏观原料平级混堆。",
            "parent": "Ece60171d74",
            "iri": "urn:kg:draft:lfp:v0.1:Eparticle0001",
            "module": "材料",
            "why_needed": "会中审计指出一次颗粒与二次颗粒需在原料/材料体系下建立显式粒度层级。",
            "source_note": "10.3390/ma12060842 | 10.1039/d3ra00183k | LFP V0.1 颗粒层级分层示范",
            "audit_status": "正式采用；原始研究连续原文与实际角色已核对",
            "adoption_status": "V0.1 示范草稿层级细化",
            "evidence": [
                {
                    "source_id": "LFPP_0107c08b61",
                    "location": "3.1. Physical Characterizations ¶1",
                    "quote": "a random aggregation phenomenon of LFP primary nanoparticles",
                    "doi": "10.3390/ma12060842",
                }
            ],
        }
    ]
    if primary is not None:
        d_primary = primary.model_dump(mode="json")
        d_primary["parent"] = "Eparticle0001"
        d_primary["why_needed"] = (
            f"{primary.why_needed}（V0.1 示范：归入颗粒形态单元层级下，区分一次晶粒与二次团聚体）"
        )
        entity_upserts.append(d_primary)

    if secondary is not None:
        d_secondary = secondary.model_dump(mode="json")
        d_secondary["parent"] = "Eparticle0001"
        d_secondary["why_needed"] = (
            f"{secondary.why_needed}（V0.1 示范：归入颗粒形态单元层级下，与一次颗粒分层）"
        )
        entity_upserts.append(d_secondary)

    return TopicDraftBundle(
        draft_id="lfp-powder-process-v0.1",
        domain_id="lfp",
        title="磷酸铁锂粉体制造：原料—工序—检测分层的行业工艺本体 V0.1",
        topic_description=(
            "围绕磷酸铁锂粉体制备的原料—工序—检测分层示范议题：区分一次/二次颗粒层级，"
            "并附 5 条来自同行评议论文正文到图谱的真实三元组与指标样例。"
        ),
        baseline_version=baseline.version,
        baseline_sha256=baseline.sha256,
        draft_label="V0.1",
        status="draft_for_audit",
        generation_mode="existing_asset",
        import_mode="subgraph_upsert",
        degradation_notice="现成资产展示／非本轮自动抽取（ZIP02 技能包待接入）；未项目回流＝非 V1",
        proposed_by=actor.name,
        created_at=utc_now_iso(),
        upserts={"entity_types": entity_upserts},
        text_samples=text_samples,
    )
