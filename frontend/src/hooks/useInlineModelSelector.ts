import { useCallback, useEffect, useMemo, useState } from 'react';
import { apiClient } from '../api/client';
import { buildComposerModelSelectorState } from '../components/common/AgentPillComposer';
import { readScopedStorage, writeScopedStorage } from '../state/sessionStorageScope';
import type { AgentConfigStatus } from '../types/ontology';

const SCOPED_MODEL_KEY = 'inline_model_choice';

function toRequestModelId(selectorValue: string): string | null {
  if (!selectorValue) return null;
  if (selectorValue === 'offline') return 'offline';
  if (selectorValue === 'auto') return 'auto';
  if (selectorValue.startsWith('cand:')) {
    const id = selectorValue.slice(5).trim();
    return id || null;
  }
  return selectorValue;
}

/**
 * Shared inline model selector controller for both Builder & Q&A pill composers (SA-20, P2-2).
 * Persists globally via `PUT /api/v1/agent/config` for admins/local mode, AND persists a
 * per-account whitelisted model override sent on each turn so non-admin `member` users can
 * genuinely switch between server-configured whitelisted models without hitting 403 dead-ends.
 */
export function useInlineModelSelector(externalConfig?: {
  agentConfig: AgentConfigStatus | null;
  onRefreshConfig?: () => Promise<void>;
}) {
  const [internalConfig, setInternalConfig] = useState<AgentConfigStatus | null>(null);
  const [localOverride, setLocalOverride] = useState<string | null>(() =>
    readScopedStorage(SCOPED_MODEL_KEY),
  );
  const [switching, setSwitching] = useState(false);

  const loadSelf = useCallback(async () => {
    try {
      const cfg = await apiClient.getAgentConfig();
      setInternalConfig(cfg);
    } catch {
      // Ignore config fetch failure
    }
  }, []);

  useEffect(() => {
    if (!externalConfig) {
      void loadSelf();
    }
  }, [externalConfig, loadSelf]);

  const effectiveConfig = externalConfig ? externalConfig.agentConfig : internalConfig;
  const derived = useMemo(
    () => buildComposerModelSelectorState(effectiveConfig),
    [effectiveConfig],
  );

  const validLocalOverride = useMemo(() => {
    if (!localOverride) return null;
    if (derived.options.length === 0) return localOverride;
    return derived.options.some((o) => o.value === localOverride) ? localOverride : null;
  }, [localOverride, derived.options]);

  const selectedValue = validLocalOverride ?? derived.value;
  const requestModelId = useMemo(
    () => (validLocalOverride ? toRequestModelId(validLocalOverride) : null),
    [validLocalOverride],
  );

  const handleSelectModel = useCallback(
    async (nextVal: string) => {
      setLocalOverride(nextVal);
      writeScopedStorage(SCOPED_MODEL_KEY, nextVal);
      setSwitching(true);
      try {
        let payload: {
          mode: string;
          provider_id?: string | null;
          model?: string | null;
        } = { mode: 'auto' };
        if (nextVal === 'offline') {
          payload = { mode: 'offline' };
        } else if (nextVal.startsWith('cand:')) {
          const candId = nextVal.slice(5);
          const matched = effectiveConfig?.candidate_models.find((c) => c.id === candId);
          if (matched) {
            payload = {
              mode: 'pi_candidate',
              provider_id: matched.provider_id,
              model: matched.model,
            };
          }
        }
        const updated = await apiClient.updateAgentConfig(payload);
        // Global default persisted (admin/local); clear local override so server config stays source of truth
        setLocalOverride(null);
        writeScopedStorage(SCOPED_MODEL_KEY, null);
        if (externalConfig) {
          await externalConfig.onRefreshConfig?.();
        } else {
          setInternalConfig(updated);
        }
      } catch {
        // Non-admin members receive 403 on global PUT; keep per-account whitelisted model override
        // and send `model_id` on every subsequent Q&A / Builder turn so selection takes real effect.
      } finally {
        setSwitching(false);
      }
    },
    [effectiveConfig, externalConfig],
  );

  return {
    agentConfig: effectiveConfig,
    selectedModelValue: selectedValue,
    requestModelId,
    modelOptions: derived.options,
    switchingModel: switching,
    handleSelectModel,
  };
}
