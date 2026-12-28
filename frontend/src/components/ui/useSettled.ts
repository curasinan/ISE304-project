import { useEffect, useState } from 'react'

const DELAY_MS = 300

/** The value after it has not changed for a moment, so that not every letter asks the API. */
export function useSettled(value: string) {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), DELAY_MS)
    return () => clearTimeout(timer)
  }, [value])
  return settled
}
