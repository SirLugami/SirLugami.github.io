import type { Notice } from '../hooks/useNotices'
import { Icon } from './Icons'

export function Notices({ notices, onDismiss }: { notices: Notice[]; onDismiss: (id: string) => void }) {
  return (
    <div className="notices" aria-live="polite">
      {notices.map((notice) => (
        <div key={notice.id} className={`notice tone-${notice.tone}`} role={notice.tone === 'error' ? 'alert' : undefined}>
          <div>
            <strong>{notice.title}</strong>
            {notice.details && notice.details.length > 0 && (
              <ul>
                {notice.details.slice(0, 5).map((detail) => (
                  <li key={detail}>{detail}</li>
                ))}
                {notice.details.length > 5 && <li>…and {notice.details.length - 5} more.</li>}
              </ul>
            )}
          </div>
          <button type="button" className="icon-button" aria-label="Dismiss" onClick={() => onDismiss(notice.id)}>
            <Icon name="close" size={14} />
          </button>
        </div>
      ))}
    </div>
  )
}
