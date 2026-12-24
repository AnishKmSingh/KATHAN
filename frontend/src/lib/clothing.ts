import type { ClothingDescription, ClothingItemStatus, ClothingPerson } from '@/types/api'

export const CLOTHING_NOTICE = 'Clothing match only – not an identification. Requires investigator confirmation.'

export const ITEM_STATUS: Record<ClothingItemStatus, { mark: string; label: string; tone: string }> = {
  match: { mark: '✓', label: 'seen', tone: 'bg-ok-soft text-ok' },
  partial: { mark: '~', label: 'partly', tone: 'bg-warn-soft text-warn' },
  no_match: { mark: '✗', label: 'not seen', tone: 'bg-danger-soft text-danger' },
  unclear: { mark: '?', label: 'cannot tell', tone: 'bg-subtle text-muted' },
  not_measured: { mark: '–', label: 'not measured', tone: 'bg-subtle text-muted' },
}

/** "red/white" -> ["red", "white"]; empty -> [] */
export function splitColours(value: string | null | undefined): [string, string] {
  const [a = '', b = ''] = (value ?? '').split('/')
  return [a, b]
}

export function joinColours(a: string, b: string): string | null {
  const parts = [a, b].filter(Boolean)
  return parts.length ? Array.from(new Set(parts)).join('/') : null
}

/** One line describing what was described: "top black; cap white; carrying laptop bag". */
export function describe(d: Pick<ClothingDescription, 'top_colour' | 'bottom_colour' | 'headwear_colour' | 'carried'>): string {
  return [
    d.top_colour && `top ${d.top_colour}`,
    d.bottom_colour && `bottom ${d.bottom_colour}`,
    d.headwear_colour && `cap/headwear ${d.headwear_colour}`,
    d.carried.length > 0 && `carrying ${d.carried.join(', ')}`,
  ].filter(Boolean).join('; ') || 'nothing described'
}

/** People with at least one item seen or partly seen, and the rest. The server has already ranked them. */
export function splitByMatch(people: ClothingPerson[]): { fitting: ClothingPerson[]; others: ClothingPerson[] } {
  const fitting = people.filter((p) => p.matched + p.partial > 0)
  return { fitting, others: people.filter((p) => p.matched + p.partial === 0) }
}

/** "2 of 3 described items seen" — a count of items, never a percentage or a probability of identity. */
export function itemsSeen(p: ClothingPerson): string {
  const partly = p.partial ? `, ${p.partial} partly` : ''
  return `${p.matched} of ${p.compared} described item${p.compared === 1 ? '' : 's'} seen${partly}`
}
