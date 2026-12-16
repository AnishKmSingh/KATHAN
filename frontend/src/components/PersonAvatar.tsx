import { initials, usePersonPhoto } from '@/lib/personPhoto'
import { cn } from '@/lib/utils'

const SIZES = {
  xs: 'size-6 text-[10px]',
  sm: 'size-8 text-[11.5px]',
  md: 'size-10 text-[13px]',
  lg: 'size-16 text-lg',
  xl: 'size-24 text-2xl',
}

/** A small round photograph, or the person's initials when there is none. */
export function PersonAvatar({
  personId,
  name,
  version,
  size = 'sm',
  src,
  className,
}: {
  personId: string
  name: string
  version: string | null | undefined
  size?: keyof typeof SIZES
  /** A local preview (e.g. a file chosen but not uploaded yet) shown instead of the stored photo. */
  src?: string | null
  className?: string
}) {
  const stored = usePersonPhoto(personId, src ? null : version)
  const url = src ?? stored
  return (
    <span
      className={cn(
        'relative inline-flex shrink-0 select-none items-center justify-center overflow-hidden rounded-full bg-brand-soft font-semibold text-brand-strong ring-1 ring-brand/15',
        SIZES[size],
        className,
      )}
      aria-hidden="true"
    >
      {url ? <img src={url} alt="" className="size-full object-cover" draggable={false} /> : initials(name)}
    </span>
  )
}
