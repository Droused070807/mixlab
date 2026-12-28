export function transitionLabel(transition) {
  return ({
    not_evaluated:'Audio not evaluated',
    metadata_only:'Metadata only · audio unlinked',
    review_required:'Recording version needs review',
    plan_available:'Cue plan available · not rendered',
    incompatible:'Cue planner rejected this pair',
    unavailable:'Audio analysis unavailable'
  })[transition?.status]||'Audio not evaluated';
}
