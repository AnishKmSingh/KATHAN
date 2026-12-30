import { useApi } from '@/hooks/useApi'
import { api } from '@/lib/api'
import type { LanguageOption } from '@/types/api'

export const MACHINE_TRANSLATION_LABEL = 'AI-generated translation – Pending Investigator Review'

let languagesOnce: Promise<LanguageOption[]> | null = null

function loadLanguages() {
  languagesOnce ??= api
    .get<LanguageOption[]>('/statements/languages')
    .then((r) => r.data)
    .catch((err: unknown) => {
      languagesOnce = null
      throw err
    })
  return languagesOnce
}

/** Languages Sarvam can transcribe and translate (loaded once). */
export function useLanguages(): LanguageOption[] {
  return useApi(loadLanguages).data ?? []
}

export function languageLabel(code: string | null, list: LanguageOption[]) {
  if (!code) return null
  const legacy: Record<string, string> = { en: 'English', hi: 'Hindi' }
  return list.find((l) => l.code.toLowerCase() === code.toLowerCase())?.name ?? legacy[code] ?? code
}
