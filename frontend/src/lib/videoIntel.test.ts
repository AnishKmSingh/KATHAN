import { describe, expect, it } from 'vitest'
import type { VideoDetection } from '@/types/api'
import { boxesAt, clock, ordinal, parseClock, pictureRect, stageState } from './videoIntel'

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
