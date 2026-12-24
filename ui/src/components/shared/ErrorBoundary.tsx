import { Component, type CSSProperties, type ReactNode } from 'react'

interface Props { children: ReactNode }
interface State { hasError: boolean; message: string }

// Plain inline styles: whatever crashed may be a part of the ui-kit.
const BUTTON: CSSProperties = { padding: '8px 16px', borderRadius: 'var(--k-radius-sm)', borderWidth: 1, borderStyle: 'solid', fontSize: 13, fontWeight: 500, cursor: 'pointer' }

export default class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props)
    this.state = { hasError: false, message: '' }
  }

  static getDerivedStateFromError(error: unknown): State {
    const message = error instanceof Error ? error.message : String(error)
    return { hasError: true, message }
  }

  handleReload = () => {
    this.setState({ hasError: false, message: '' })
    window.location.reload()
  }

  render() {
    if (this.state.hasError) {
      return (
        <div style={{
          display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 16,
          boxSizing: 'border-box', height: '100%', minHeight: 320, padding: 32, textAlign: 'center',
          background: 'var(--k-bg)', color: 'var(--k-fg)', fontFamily: 'var(--k-font)', fontSize: 13,
        }}>
          <div style={{ fontSize: 36, opacity: 0.3 }}>⚠</div>
          <div style={{ fontSize: 15, fontWeight: 500 }}>Something went wrong</div>
          <div style={{
            maxWidth: 448, padding: '8px 12px', borderRadius: 'var(--k-radius-sm)', overflowWrap: 'break-word',
            background: 'var(--k-surface)', color: 'var(--k-dim)', fontFamily: 'var(--k-font-mono)', fontSize: 12,
          }}>
            {this.state.message}
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="button" onClick={() => this.setState({ hasError: false, message: '' })}
              style={{ ...BUTTON, background: 'var(--k-surface-2)', color: 'var(--k-fg)', borderColor: 'var(--k-rule)' }}>
              Try again
            </button>
            <button type="button" onClick={this.handleReload}
              style={{ ...BUTTON, background: 'var(--k-accent)', color: 'var(--k-on-accent)', borderColor: 'var(--k-accent)' }}>
              Reload
            </button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}
