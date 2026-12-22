import type { ReactNode } from 'react'

interface Props {
  tone: 'loading' | 'error' | 'empty'
  title: string
  progress?: number
  children?: ReactNode
}

/** Centered message for loading, empty and error states. */
export function StateOverlay({ tone, title, progress, children }: Props) {
  return (
    <div className={`state-overlay state-${tone}`} role={tone === 'error' ? 'alert' : 'status'}>
      <div className="state-card">
        {tone === 'loading' && <span className="spinner" aria-hidden="true" />}
        <h2>{title}</h2>
        {progress !== undefined && <progress max={1} value={progress} aria-label="Layout progress" />}
        {children}
      </div>
    </div>
  )
}
