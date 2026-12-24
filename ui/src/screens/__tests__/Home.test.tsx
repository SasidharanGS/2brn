import { describe, it, expect } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom'
import Home from '../Home'

// Probe that surfaces where the ask box navigated to, plus the question it
// carried in router state — lets us assert the ask → Chat behaviour.
function ChatProbe() {
  const loc = useLocation()
  const q = (loc.state as { initialQuestion?: string } | null)?.initialQuestion
  return <div>chat-screen:{q}</div>
}

function renderHome() {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/chat" element={<ChatProbe />} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('Home (unified screen)', () => {
  it('renders heading, ask box and the 4 nav tiles', () => {
    renderHome()
    expect(screen.getByRole('heading', { name: /your second brain/i })).toBeInTheDocument()
    expect(screen.getByPlaceholderText(/ask anything/i)).toBeInTheDocument()
    for (const title of ['Journal', 'Timeline', 'Insights', 'Settings']) {
      expect(screen.getByText(title)).toBeInTheDocument()
    }
  })

  it('submitting the ask box navigates to Chat with the question', () => {
    renderHome()
    fireEvent.change(screen.getByPlaceholderText(/ask anything/i), { target: { value: 'what did I do?' } })
    fireEvent.click(screen.getByRole('button', { name: /ask/i }))
    expect(screen.getByText('chat-screen:what did I do?')).toBeInTheDocument()
  })

  it('does not navigate when the question is blank (button stays disabled)', () => {
    renderHome()
    const btn = screen.getByRole('button', { name: /ask/i }) as HTMLButtonElement
    expect(btn.disabled).toBe(true)
    fireEvent.click(btn)
    expect(screen.queryByText(/chat-screen:/)).not.toBeInTheDocument()
  })

  it('gives every tile both a line icon and an emoji, for the theme to pick from', () => {
    renderHome()
    for (const title of ['Journal', 'Timeline', 'Insights', 'Settings']) {
      const icon = screen.getByText(title).closest('button')?.querySelector('.k-icon')
      expect(icon).toHaveAttribute('data-emoji')
      expect(icon?.querySelector('svg')).toBeInTheDocument()
    }
  })
})
