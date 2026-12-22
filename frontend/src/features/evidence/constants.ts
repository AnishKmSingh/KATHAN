export const CATEGORIES = ['gps', 'call', 'wifi', 'device', 'cctv', 'video', 'other'] as const

export const EVIDENCE_ACCEPT = '.csv,.json,.txt,.pdf,.mp4,.mov,.avi,.mkv,.mp3,.mpeg,.mpga'

export const MB = 1024 * 1024
const MAX_RECORD_MB = 25
const MAX_VIDEO_MB = 2048

export const maxUploadMb = (video: boolean) => (video ? MAX_VIDEO_MB : MAX_RECORD_MB)
