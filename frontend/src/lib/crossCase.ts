import { Fingerprint, Phone, ScanFace, Smartphone, UserRound, type LucideIcon } from 'lucide-react'
import type { CrossCaseKind, MatchClass } from '@/types/api'

export const SEARCH_KINDS: { id: CrossCaseKind; label: string; icon: LucideIcon; placeholder: string; hint: string }[] = [
  { id: 'person', label: 'Person', icon: UserRound, placeholder: "Enter a person's name or alias", hint: 'Full or partial name. Capital letters and extra spaces do not matter.' },
  { id: 'face', label: 'Face', icon: ScanFace, placeholder: '', hint: 'Choose a reference photograph from one of your cases.' },
  { id: 'phone', label: 'Phone Number', icon: Phone, placeholder: 'Enter a phone number, e.g. +91 98765 43210', hint: 'Country codes, spaces and dashes do not matter.' },
  { id: 'device', label: 'Device ID', icon: Smartphone, placeholder: 'Enter a device identifier, e.g. DEV-D401', hint: 'Exact device ID, in any capitalisation.' },
  { id: 'other', label: 'Other Identifier', icon: Fingerprint, placeholder: 'Enter an email, vehicle registration or another identifier', hint: 'Exact value, wherever it is recorded. Spaces and dashes do not matter.' },
]

export const MATCH_CLASS: Record<MatchClass, { label: string; tone: string; description: string }> = {
  human_verified: { label: 'Human-verified match', tone: 'bg-ok-soft text-ok ring-ok/20', description: 'An investigator confirmed that this is the same person or identifier.' },
  rejected: { label: 'Rejected match', tone: 'bg-danger-soft text-danger ring-danger/20', description: 'An investigator decided that these are not the same.' },
  needs_review: { label: 'Requires review', tone: 'bg-info-soft text-info ring-info/20', description: 'An investigator asked for this match to be checked further.' },
  exact_identifier: { label: 'Exact identifier match', tone: 'bg-brand-soft text-brand-strong ring-brand/20', description: 'The same phone number, device ID or other identifier is recorded in each case.' },
  possible_identity: { label: 'Possible identity match', tone: 'bg-warn-soft text-warn ring-warn/20', description: 'The same name together with a shared phone number or device ID, or the same photograph file. Still needs human verification.' },
  name: { label: 'Name match', tone: 'bg-subtle text-ink-2 ring-ink/10', description: 'Only the name matches. Two people can share a name.' },
}

export const DECISIONS = [
  { id: 'confirmed', label: 'Confirm' },
  { id: 'needs_review', label: 'Requires review' },
  { id: 'rejected', label: 'Reject' },
] as const

/** Where each case card sits around the person in the connection map, in percent of the map. */
export function mapPositions(n: number): { x: number; y: number }[] {
  if (n <= 0) return []
  if (n === 1) return [{ x: 82, y: 50 }]
  if (n === 2) return [{ x: 16, y: 50 }, { x: 84, y: 50 }]
  return Array.from({ length: n }, (_, i) => {
    const angle = Math.PI + (2 * Math.PI * i) / n // start on the left, go round clockwise
    return { x: Math.round(50 + 36 * Math.cos(angle)), y: Math.round(50 + 38 * Math.sin(angle)) }
  })
}

export const FACE_NOTE =
  'KATHAN does not compare faces. A face search finds the same photograph file (identical SHA-256) in other cases. Facial similarity would need a face-recognition model on the server; none is installed, and photographs are never sent to an outside service.'
