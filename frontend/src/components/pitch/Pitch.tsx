import type { ReactNode } from 'react'
import { GRASS, GRASS_STRIPE, LINES } from './colors'
import { PITCH_LENGTH, PITCH_WIDTH } from './geometry'

const MARGIN = 3.5
const STRIPE = PITCH_LENGTH / 10

interface PitchProps {
  label: string
  /** Drawn on the grass, under the lines. */
  underLines?: ReactNode
  children?: ReactNode
}

/** A pitch drawn to scale. Its contents are drawn in metres, with (0, 0) at the top left corner. */
export function Pitch({ label, underLines, children }: PitchProps) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox={`${-MARGIN} ${-MARGIN} ${PITCH_LENGTH + 2 * MARGIN} ${PITCH_WIDTH + 2 * MARGIN}`}
      role="group"
      aria-label={label}
      className="block h-auto w-full rounded-lg"
    >
      <rect
        x={-MARGIN}
        y={-MARGIN}
        width={PITCH_LENGTH + 2 * MARGIN}
        height={PITCH_WIDTH + 2 * MARGIN}
        fill={GRASS}
      />
      {[0, 2, 4, 6, 8].map((n) => (
        <rect key={n} x={n * STRIPE} width={STRIPE} height={PITCH_WIDTH} fill={GRASS_STRIPE} />
      ))}
      {underLines}
      <g fill="none" stroke={LINES} strokeWidth="0.3">
        <rect width={PITCH_LENGTH} height={PITCH_WIDTH} />
        <path d="M52.5 0V68" />
        <circle cx="52.5" cy="34" r="9.15" />
        <path d="M0 13.84H16.5V54.16H0M0 24.84H5.5V43.16H0M0 30.34H-1.8V37.66H0M16.5 26.69A9.15 9.15 0 0 1 16.5 41.31" />
        <path d="M105 13.84H88.5V54.16H105M105 24.84H99.5V43.16H105M105 30.34H106.8V37.66H105M88.5 26.69A9.15 9.15 0 0 0 88.5 41.31" />
      </g>
      <g fill={LINES}>
        <circle cx="52.5" cy="34" r="0.5" />
        <circle cx="11" cy="34" r="0.5" />
        <circle cx="94" cy="34" r="0.5" />
      </g>
      {children}
    </svg>
  )
}

/** A short message in the middle of the pitch. */
export function PitchMessage({ children }: { children: string }) {
  return (
    <g>
      <rect x="28.5" y="29.5" width="48" height="9" rx="1.5" fill="#10291f" />
      <text x="52.5" y="35" fontSize="2.8" fontWeight="600" textAnchor="middle" fill="#ffffff">
        {children}
      </text>
    </g>
  )
}
