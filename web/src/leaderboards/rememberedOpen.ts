import { type SyntheticEvent, useState } from 'react'

function load(key: string): boolean {
  try {
    return localStorage.getItem(key) === 'true'
  } catch {
    return false
  }
}

export function useRememberedOpen(
  key: string,
): [boolean, (event: SyntheticEvent<HTMLDetailsElement>) => void] {
  const [open, setOpen] = useState(() => load(key))

  function toggle(event: SyntheticEvent<HTMLDetailsElement>) {
    const next = event.currentTarget.open
    setOpen(next)
    try {
      localStorage.setItem(key, String(next))
    } catch {
      // Storage can be unavailable (private windows); the panel just won't stay open.
    }
  }

  return [open, toggle]
}
