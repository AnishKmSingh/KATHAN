import { describe, expect, it } from 'vitest'
import { languageLabel, MACHINE_TRANSLATION_LABEL } from './statementLanguage'

const list = [
  { code: 'ml-IN', name: 'Malayalam' },
  { code: 'en-IN', name: 'English' },
]

describe('languageLabel', () => {
  it('names supported languages, legacy codes and unknown codes', () => {
    expect(languageLabel('ml-IN', list)).toBe('Malayalam')
    expect(languageLabel('ML-in', list)).toBe('Malayalam')
    expect(languageLabel('hi', list)).toBe('Hindi')
    expect(languageLabel('xx-IN', list)).toBe('xx-IN')
    expect(languageLabel(null, list)).toBeNull()
  })
})

it('labels machine translations exactly as required', () => {
  expect(MACHINE_TRANSLATION_LABEL).toBe('AI-generated translation – Pending Investigator Review')
})
