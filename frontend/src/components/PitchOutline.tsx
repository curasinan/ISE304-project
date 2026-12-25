/** Decorative pitch in metres (105 x 68). */
export function PitchOutline({ className }: { className?: string }) {
  return (
    <svg viewBox="-3 -1 109 70" aria-hidden className={className} fill="none" stroke="currentColor" strokeWidth="0.25">
      <rect width="105" height="68" />
      <path d="M52.5 0V68" />
      <circle cx="52.5" cy="34" r="9.15" />
      <path d="M0 13.84H16.5V54.16H0M0 24.84H5.5V43.16H0M0 30.34H-1.5V37.66H0M16.5 26.69A9.15 9.15 0 0 1 16.5 41.31" />
      <path d="M105 13.84H88.5V54.16H105M105 24.84H99.5V43.16H105M88.5 26.69A9.15 9.15 0 0 0 88.5 41.31" />
      <g fill="currentColor" stroke="none">
        <circle cx="52.5" cy="34" r="0.4" />
        <circle cx="11" cy="34" r="0.4" />
        <circle cx="94" cy="34" r="0.4" />
      </g>
    </svg>
  )
}
