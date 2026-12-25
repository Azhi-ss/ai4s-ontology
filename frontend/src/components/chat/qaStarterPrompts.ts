import {
  ATLAS_V1_MODULE_MAP,
  type AgentScope,
  type AtlasModuleId,
  type DomainInfo,
} from '../../types/ontology';

export function buildQaStarterPrompts(opts: {
  selectedScopes: AgentScope[];
  domains: DomainInfo[];
  domainId: string;
  fallbackDomainName?: string;
}): string[] {
  const { selectedScopes, domains, domainId, fallbackDomainName } = opts;
  const resolveDisplayName = (did: string): string => {
    const found = domains.find((d) => d.id === did);
    if (found?.display_name) return found.display_name;
    if (did === domainId && fallbackDomainName) return fallbackDomainName;
    return did;
  };
  if (selectedScopes.length > 1) {
    const names = selectedScopes
      .map((s) => resolveDisplayName(s.domain_id).trim())
      .filter(Boolean);
    const joinedNames =
      names.length === 0
        ? '已选材料领域'
        : names.length === 2
          ? names.join('与')
          : names.join('、');
    return [
      `对比${joinedNames}的核心制备加工工序流程、关键设备及工艺控制条件`,
      `对比${joinedNames}中热处理或烧结工艺对微观组织演化与关键性能指标的影响`,
      `对比${joinedNames}的常见缺陷或杂质来源、表征检测方法与质量验收判据`,
    ];
  }
  const primaryScope = selectedScopes[0];
  const primaryDid = primaryScope?.domain_id ?? domainId;
  const targetName = resolveDisplayName(primaryDid).trim() || '当前材料';
  const primaryMod =
    primaryScope?.module_id && primaryScope.module_id in ATLAS_V1_MODULE_MAP
      ? ATLAS_V1_MODULE_MAP[primaryScope.module_id as AtlasModuleId]
      : null;
  const domainMeta = domains.find((d) => d.id === primaryDid);
  const curated = (domainMeta?.suggested_questions ?? [])
    .map((q) => q.trim())
    .filter(Boolean);
  if (primaryMod) {
    const modPrompts = [
      `围绕${targetName}的${primaryMod.name}模块，核心概念、边界与关键指标有哪些馆藏依据？`,
      `${targetName}${primaryMod.name}的关键约束、典型参数窗口与上下游接口如何界定？`,
      `对比${targetName}${primaryMod.name}中常见异常现象与馆藏文献给出的控制依据`,
    ];
    const explicitModQuestions = (
      domainMeta?.module_suggested_questions?.[primaryMod.id] ?? []
    )
      .map((q) => q.trim())
      .filter(Boolean);
    const modIdRegex = new RegExp(`\\b${primaryMod.id}\\b`, 'i');
    const matchedCurated = curated.filter(
      (q) => modIdRegex.test(q) || q.includes(primaryMod.name),
    );
    const moduleQuestions =
      explicitModQuestions.length > 0 ? explicitModQuestions : matchedCurated;
    if (moduleQuestions.length > 0) {
      const paddedMod = moduleQuestions.slice(0, 3);
      for (const mp of modPrompts) {
        if (paddedMod.length >= 3) break;
        if (!paddedMod.includes(mp)) paddedMod.push(mp);
      }
      return paddedMod;
    }
    if (curated.length >= 3) {
      return curated.slice(0, 3);
    }
    if (curated.length > 0) {
      const padded = [...curated];
      for (const mp of modPrompts) {
        if (padded.length >= 3) break;
        if (!padded.includes(mp)) padded.push(mp);
      }
      return padded;
    }
    return modPrompts;
  }
  if (curated.length >= 3) {
    return curated.slice(0, 3);
  }
  const fallbackPrompts = [
    `${targetName}生产制备的核心工序如何前后衔接并配置关键设备与工艺控制参数？`,
    `${targetName}的关键热加工或合成工艺条件如何调控微观组织结构与核心性能指标？`,
    `${targetName}常见缺陷或杂质有哪些表征检测方法、工艺成因与质量控制措施？`,
  ];
  if (curated.length > 0) {
    const padded = [...curated];
    for (const fb of fallbackPrompts) {
      if (padded.length >= 3) break;
      if (!padded.includes(fb)) padded.push(fb);
    }
    return padded;
  }
  return fallbackPrompts;
}
