import type { CaseStats } from '@/types/api'

/**
 * The investigation workflow, from statement to report. A stage counts as done only
 * when the case data shows it: progress is never estimated or invented.
 */
export function workflowSteps(s: CaseStats) {
  const analysed = !!s.last_analysis_at
  return [
    { label: 'Add statements', short: 'Statements', done: s.statements > 0, to: 'statements', detail: `${s.statements} statement(s)` },
    { label: 'Extract claims', short: 'Claims', done: s.claims > 0, to: s.statements > 0 ? 'statements' : 'claims', detail: `${s.claims} claim(s)` },
    { label: 'Upload evidence', short: 'Evidence', done: s.evidence_items > 0, to: 'evidence', detail: `${s.evidence_records} record(s)` },
    { label: 'Run analysis', short: 'Analysis', done: analysed, to: 'analysis', detail: analysed ? `${s.findings} finding(s)` : 'not run' },
    { label: 'Review findings', short: 'Review', done: analysed && s.findings_pending_review === 0, to: 'analysis', detail: `${s.findings_pending_review} pending` },
    { label: 'Generate report', short: 'Report', done: s.reports > 0, to: 'reports', detail: `${s.reports} report(s)` },
  ]
}

/** Where the analysis stands, in words. */
export function analysisState(s: CaseStats): { label: string; tone: 'muted' | 'warn' | 'ok' | 'brand' } {
  if (!s.last_analysis_at) return { label: 'Not analysed yet', tone: 'muted' }
  if (s.findings_pending_review > 0) return { label: `${s.findings_pending_review} finding(s) awaiting review`, tone: 'warn' }
  if (s.findings === 0) return { label: 'Analysed · no findings', tone: 'brand' }
  return { label: 'Analysed · all findings reviewed', tone: 'ok' }
}
