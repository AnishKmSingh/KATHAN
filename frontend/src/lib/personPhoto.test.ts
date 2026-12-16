import { describe, expect, it } from 'vitest'
import { initials } from './personPhoto'

describe('initials', () => {
  it('uses the first and last name', () => {
    expect(initials('Vikram Rao')).toBe('VR')
    expect(initials('  meera   devi  sharma ')).toBe('MS')
  })
  it('handles one name and empty names', () => {
    expect(initials('Arjun')).toBe('A')
    expect(initials('')).toBe('?')
  })
})
