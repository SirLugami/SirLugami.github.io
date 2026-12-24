import { useCallback, useEffect, useRef } from 'react'
import { ErrorBoundary } from './components/ErrorBoundary'
import { Explorer } from './components/Explorer'
import { Notices } from './components/Notices'
import { StateOverlay } from './components/StateOverlay'
import { TopBar } from './components/TopBar'
import { useFileDrop } from './hooks/useFileDrop'
import { useGraphData } from './hooks/useGraphData'
import { useNotices } from './hooks/useNotices'

export default function App() {
  const { state, loadPublished, importFiles } = useGraphData()
  const { notices, notify, dismiss } = useNotices()
  const fileInput = useRef<HTMLInputElement>(null)

  const openFiles = useCallback(
    async (files: File[]) => {
      if (files.length === 0) return
      const error = await importFiles(files)
      if (error) {
        notify({
          id: 'import-error',
          tone: 'error',
          title: `Could not open ${files.map((file) => file.name).join(', ')}`,
          details: [error.message, ...error.issues],
        })
      } else {
        dismiss('import-error')
      }
    },
    [importFiles, notify, dismiss],
  )
  const pickFile = useCallback(() => fileInput.current?.click(), [])
  const dragging = useFileDrop(openFiles)

  useEffect(() => {
    if (state.status !== 'ready') return
    if (state.data.warnings.length === 0) dismiss('data-warnings')
    else notify({ id: 'data-warnings', tone: 'warning', title: 'Loaded with warnings', details: state.data.warnings })
  }, [state, notify, dismiss])

  return (
    <>
      {state.status === 'ready' ? (
        <ErrorBoundary key={state.version}>
          <Explorer
            data={state.data}
            source={state.source}
            onImport={pickFile}
            onShowPublished={() => void loadPublished()}
            notify={notify}
          />
        </ErrorBoundary>
      ) : (
        <div className="app">
          <TopBar onImport={pickFile} />
          <main className="workspace">
            <div className="stage">
              {state.status === 'loading' ? (
                <StateOverlay tone="loading" title="Loading graph data…" />
              ) : (
                <StateOverlay tone="error" title="Couldn’t load the graph">
                  <p>{state.error.message}</p>
                  {state.error.issues.length > 0 && (
                    <ul>
                      {state.error.issues.map((issue) => (
                        <li key={issue}>{issue}</li>
                      ))}
                    </ul>
                  )}
                  <div className="button-row">
                    <button type="button" className="button ghost" onClick={() => void loadPublished()}>
                      Try again
                    </button>
                    <button type="button" className="button" onClick={pickFile}>
                      Open a JSON file
                    </button>
                  </div>
                </StateOverlay>
              )}
            </div>
          </main>
        </div>
      )}

      <input
        ref={fileInput}
        type="file"
        accept=".json,application/json"
        multiple
        hidden
        data-testid="file-input"
        onChange={(event) => {
          const files = Array.from(event.target.files ?? [])
          event.target.value = '' // allow picking the same file again
          if (files.length > 0) void openFiles(files)
        }}
      />
      {dragging && (
        <div className="drop-overlay" aria-hidden="true">
          <p>Drop graph JSON files to open or merge them</p>
          <span>They stay in your browser.</span>
        </div>
      )}
      <Notices notices={notices} onDismiss={dismiss} />
    </>
  )
}
