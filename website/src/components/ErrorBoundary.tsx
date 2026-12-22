import { Component, type ReactNode } from 'react'
import { StateOverlay } from './StateOverlay'

/** Keeps an unexpected rendering error from leaving a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <div className="app">
        <main className="workspace">
          <div className="stage">
            <StateOverlay tone="error" title="Something went wrong while showing the graph">
              <p>{this.state.error.message}</p>
              <button type="button" className="button" onClick={() => window.location.reload()}>
                Reload
              </button>
            </StateOverlay>
          </div>
        </main>
      </div>
    )
  }
}
