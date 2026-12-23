import { describe, expect, it } from 'vitest'
import type { VideoDetection } from '@/types/api'
import { boxesAt, clock, lastSeenStart, normalisePlate, ordinal, parseClock, pictureRect, plateDisplay, reviewRank, stageState } from './videoIntel'

const det = (track: number, seconds: number): VideoDetection => ({
  appearance_id: `a${track}`, track_id: track, frame_number: Math.round(seconds * 25), seconds, label: 'person', confidence: 0.8, box: [0, 0, 10, 10],
})

describe('video intelligence helpers', () => {
  it('writes video positions to a tenth of a second', () => {
    expect(clock(0)).toBe('00:00.0')
    expect(clock(75.26)).toBe('01:15.3')
    expect(clock(3725.04)).toBe('1:02:05.0')
  })

  it('writes ordinals', () => {
    expect([1, 2, 3, 4, 11, 12, 13, 22].map(ordinal)).toEqual(['1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '22nd'])
  })

  it('reads times typed as m:ss or seconds', () => {
    expect(parseClock('2:30')).toBe(150)
    expect(parseClock('150')).toBe(150)
    expect(parseClock('1:02:05')).toBe(3725)
    expect(parseClock('')).toBeNull()
    expect(parseClock('two')).toBeNull()
  })

  it('places boxes inside the letterboxed picture', () => {
    // A 1920x1080 video in a 960x720 element: 540 px tall picture, 90 px bars above and below.
    expect(pictureRect(960, 720, 1920, 1080)).toEqual({ x: 0, y: 90, scale: 0.5 })
    expect(pictureRect(0, 0, 1920, 1080).scale).toBe(0)
  })

  it('shows each track only near an analysed frame', () => {
    const d = [det(1, 10.0), det(1, 10.2), det(2, 10.4), det(1, 12.0)]
    expect(boxesAt(d, 10.15, 0.12).map((x) => [x.track_id, x.seconds])).toEqual([[1, 10.2]])
    expect(boxesAt(d, 10.35, 0.12).map((x) => x.track_id)).toEqual([2])
    expect(boxesAt(d, 11.0, 0.12)).toEqual([]) // between analysed frames: nothing lingers
  })

  it('reports only stages that really happened', () => {
    expect(stageState({ status: 'running', stage: 'detecting' }, 'reading_video')).toBe('done')
    expect(stageState({ status: 'running', stage: 'detecting' }, 'detecting')).toBe('current')
    expect(stageState({ status: 'running', stage: 'detecting' }, 'saving_results')).toBe('todo')
    expect(stageState({ status: 'running', stage: 'verifying_original' }, 'preparing_playback')).toBe('skipped')
    expect(stageState({ status: 'completed', stage: 'completed' }, 'preparing_playback')).toBe('skipped')
  })
})

describe('number plates', () => {
  it('shows registration numbers the way they are written on Indian plates', () => {
    expect(plateDisplay('DL8CAF1234')).toBe('DL 8 CAF 1234')
    expect(plateDisplay('KL498262')).toBe('KL 49 8262')
    expect(plateDisplay('KA01A1234')).toBe('KA 01 A 1234')
    expect(plateDisplay('22BH1234AA')).toBe('22 BH 1234 AA')
    expect(plateDisplay('F1234')).toBe('F1234')
    expect(plateDisplay(null)).toBe('')
  })
  it('keeps only plate characters of what the investigator typed, and ? for unknown ones', () => {
    expect(normalisePlate(' dl-8c af 12?? ')).toBe('DL8CAF12??')
  })
  it('lists confirmed matches first and rejected ones last', () => {
    const r = (status?: 'confirmed' | 'rejected' | 'needs_review') => ({ review: status ? { status, note: null, reviewed_by_name: null, reviewed_at: '' } : null })
    expect([r('rejected'), r(), r('confirmed'), r('needs_review')].map(reviewRank)).toEqual([2, 1, 0, 1])
  })
})

describe('lastSeenStart', () => {
  it('opens 5 seconds before the person is last seen, never before the start', () => {
    expect(lastSeenStart({ last_seen_seconds: 98 })).toBe(93)
    expect(lastSeenStart({ last_seen_seconds: 3 })).toBe(0)
  })
  it('has nothing to open when last seen is missing', () => {
    expect(lastSeenStart({})).toBeNull()
    expect(lastSeenStart({ last_seen_seconds: null })).toBeNull()
    expect(lastSeenStart(undefined)).toBeNull()
  })
})
