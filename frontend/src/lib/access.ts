import type { CaseRole, CaseSummary } from '@/types/api'

/**
 * Roles from least to most access. The server enforces them on every request (backend/app/services/access.py);
 * here they only decide which buttons to show.
 */
const ORDER: CaseRole[] = ['viewer', 'analyst', 'editor', 'owner']

export const ROLE_INFO: Record<CaseRole, { label: string; description: string; tone: string }> = {
  owner: { label: 'Owner', description: 'Full control, including access, ownership and permanent deletion.', tone: 'bg-brand text-white' },
  editor: { label: 'Editor', description: 'Edit case details, statements and claims, plus everything an Analyst can do.', tone: 'bg-brand-soft text-brand-strong' },
  analyst: { label: 'Analyst', description: 'Upload evidence, run analysis, review findings and generate reports.', tone: 'bg-info-soft text-info' },
  viewer: { label: 'Viewer', description: 'Read the case, its records and its reports. No changes.', tone: 'bg-subtle text-ink-2' },
}

export const ASSIGNABLE_ROLES = ['viewer', 'analyst', 'editor'] as const

export function hasRole(c: Pick<CaseSummary, 'my_role'>, role: CaseRole) {
  return c.my_role !== null && ORDER.indexOf(c.my_role) >= ORDER.indexOf(role)
}

/** Whether to offer work in the case. An archived case is read-only, so nobody can add or edit until it is restored. */
export function atLeast(c: Pick<CaseSummary, 'my_role' | 'status'>, role: CaseRole) {
  return hasRole(c, role) && !(c.status === 'archived' && (role === 'analyst' || role === 'editor'))
}
