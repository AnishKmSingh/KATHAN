export const CATEGORIES = ['gps', 'call', 'wifi', 'device', 'cctv', 'video', 'other'] as const

/** MP3 audio; WhatsApp and others save it as .mpeg. */
export const isAudioFile = (name: string) => /\.(mp3|mpeg|mpga)$/i.test(name)

export const EVIDENCE_ACCEPT = '.csv,.json,.txt,.pdf,.mp4,.mp3,.mpeg,.mpga'

export const MB = 1024 * 1024
const MAX_RECORD_MB = 25
const MAX_VIDEO_MB = 200

export const maxUploadMb = (video: boolean) => (video ? MAX_VIDEO_MB : MAX_RECORD_MB)
