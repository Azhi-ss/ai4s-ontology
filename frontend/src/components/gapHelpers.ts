import type { GapCandidate } from '../types/ontology';

export function isActionableGap(gap: GapCandidate): boolean {
  if (
    gap.gap_type === 'missing_source_file' ||
    gap.gap_type === 'in_graph_missing_anchor'
  ) {
    return false;
  }
  if (gap.gap_type === 'owner_registered') {
    return (
      gap.confirmation_state !== 'dismissed' &&
      gap.confirmation_state !== 'linked_proposal'
    );
  }
  return gap.confirmation_state === 'unconfirmed';
}
