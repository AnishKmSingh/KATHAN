export const CATEGORIES = ['gps', 'call', 'wifi', 'device', 'cctv', 'video', 'other'] as const

export const MB = 1024 * 1024
const MAX_RECORD_MB = 25
const MAX_VIDEO_MB = 200

export const maxUploadMb = (video: boolean) => (video ? MAX_VIDEO_MB : MAX_RECORD_MB)
