import { describe, expect, it } from 'vitest'
import { categoryForFile, categoryProblem, EVIDENCE_GROUPS, groupEvidence, groupOf, groupStatus, serverCategory } from './evidenceGroups'

const item = (id: string, category: string, original_filename: string) => ({ id, category, original_filename })
const statuses = (...s: string[]) => s.map((processing_status) => ({ processing_status }))

describe('evidence groups', () => {
  it('puts footage and camera metadata together, and separates calls from other audio', () => {
    expect(groupOf(item('1', 'video', 'cam1.mp4'))).toBe('cctv')
    expect(groupOf(item('2', 'cctv', 'events.csv'))).toBe('cctv')
    expect(groupOf(item('3', 'call', 'call.mp3'))).toBe('call')
    expect(groupOf(item('4', 'call', 'cdr.csv'))).toBe('call')
    expect(groupOf(item('5', 'other', 'NOTE.MPEG'))).toBe('audio')
    expect(groupOf(item('6', 'other', 'letter.pdf'))).toBe('other')
    expect(groupOf(item('7', 'something-new', 'x.csv'))).toBe('other')
  })

  it('keeps every item once, unchanged and in order', () => {
    const items = [item('a', 'video', '1.mp4'), item('b', 'gps', 'g.csv'), item('c', 'video', '2.mp4'), item('d', 'cctv', 'm.json')]
    const groups = groupEvidence(items)
    expect(groups.cctv.map((i) => i.id)).toEqual(['a', 'c', 'd'])
    expect(groups.cctv[0]).toBe(items[0])
    expect(EVIDENCE_GROUPS.flatMap((g) => groups[g.id])).toHaveLength(items.length)
  })

  it('shows a problem in any file before the rest', () => {
    expect(groupStatus([])).toBeNull()
    expect(groupStatus(statuses('processed', 'failed', 'partially_processed'))?.label).toBe('1 failed')
    expect(groupStatus(statuses('processed', 'partially_processed'))?.label).toBe('1 partially parsed')
    expect(groupStatus(statuses('stored_only', 'stored_only'))?.label).toBe('Stored')
    expect(groupStatus(statuses('stored_only', 'processed'))?.label).toBe('Parsed and stored')
    expect(groupStatus(statuses('processed'))?.label).toBe('Parsed')
  })
})

describe('upload category', () => {
  it('follows the picked file but keeps the chosen category where it fits', () => {
    expect(categoryForFile('cam.mp4', 'gps')).toBe('video')
    expect(categoryForFile('events.csv', 'video')).toBe('cctv')
    expect(categoryForFile('call.mp3', 'call')).toBe('call')
    expect(categoryForFile('note.mp3', 'gps')).toBe('audio')
    expect(categoryForFile('notes.pdf', 'audio')).toBe('other')
    expect(categoryForFile('wifi.csv', 'wifi')).toBe('wifi')
  })

  it('refuses mismatches and sends only categories the server knows', () => {
    expect(categoryProblem('a.csv', 'audio')).toMatch(/MP3/)
    expect(categoryProblem('a.csv', 'video')).toMatch(/MP4/)
    expect(categoryProblem('a.mp4', 'cctv')).toMatch(/CCTV \/ video/)
    expect(categoryProblem('a.mp3', 'audio')).toBeNull()
    expect(serverCategory('audio')).toBe('other')
    expect(serverCategory('wifi')).toBe('wifi')
  })
})
