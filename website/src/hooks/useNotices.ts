import { useCallback, useRef, useState } from 'react'

export interface Notice {
  id: string
  tone: 'info' | 'warning' | 'error'
  title: string
  details?: string[]
}

export type Notify = (notice: Omit<Notice, 'id'> & { id?: string }) => void

/** Small stack of messages; informational ones disappear on their own. */
export function useNotices() {
  const [notices, setNotices] = useState<Notice[]>([])
  const counter = useRef(0)

  const dismiss = useCallback((id: string) => {
    setNotices((list) => list.filter((notice) => notice.id !== id))
  }, [])

  const notify = useCallback<Notify>(
    (notice) => {
      const id = notice.id ?? `notice-${++counter.current}`
      setNotices((list) => [...list.filter((n) => n.id !== id), { ...notice, id }].slice(-3))
      if (notice.tone === 'info') window.setTimeout(() => dismiss(id), 5000)
    },
    [dismiss],
  )

  return { notices, notify, dismiss }
}
