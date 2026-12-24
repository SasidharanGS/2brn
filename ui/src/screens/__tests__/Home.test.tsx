import { describe, it, expect } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom'
import { KitProvider } from '../../ui-kit'
import type { Skin } from '../../theme/ThemeContext'
import Home from '../Home'

// Probe that surfaces where the ask box navigated to, plus the question it
// carried in router state — lets us assert the ask → Chat behaviour.
function ChatProbe() {
  const loc = useLocation()
  const q = (loc.state as { initialQuestion?: string } | null)?.initialQuestion
  return <div>chat-screen:{q}</div>
}

function renderHome(skin: Skin) {
  return render(
    <KitProvider skin={skin}>
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/chat" element={<ChatProbe />} />
        </Routes>
      </MemoryRouter>
    </KitProvider>,
  )
}

describe('Home (unified screen)', () => {
  it.each<[Skin, string]>([['modern', 'Your Second Brain'], ['minimal', 'your second brain']])('shows the %s title as "%s"', (skin, title) => {
    renderHome(skin)
    expect(screen.getByRole('heading', { name: title })).toBeInTheDocument()
  })

  it.each<Skin>(['modern', 'minimal'])('renders heading, ask box and the 4 nav tiles in %s skin', skin => {
    renderHome(skin)
    expect(screen.getByRole('heading', { name: /your second brain/i })).toBeInTheDocument()
    expect(screen.getByPlaceholderText(/ask anything/i)).toBeInTheDocument()
    for (const title of ['Journal', 'Timeline', 'Insights', 'Settings']) {
      expect(screen.getByText(title)).toBeInTheDocument()
    }
  })

  it('submitting the ask box navigates to Chat with the question', () => {
    renderHome('modern')
    fireEvent.change(screen.getByPlaceholderText(/ask anything/i), { target: { value: 'what did I do?' } })
    fireEvent.click(screen.getByRole('button', { name: /ask/i }))
    expect(screen.getByText('chat-screen:what did I do?')).toBeInTheDocument()
  })

  it('does not navigate when the question is blank (button stays disabled)', () => {
    renderHome('modern')
    const btn = screen.getByRole('button', { name: /ask/i }) as HTMLButtonElement
    expect(btn.disabled).toBe(true)
    fireEvent.click(btn)
    expect(screen.queryByText(/chat-screen:/)).not.toBeInTheDocument()
  })

  it('gives every tile both a line icon and an emoji, for the theme to pick from', () => {
    renderHome('modern')
    for (const title of ['Journal', 'Timeline', 'Insights', 'Settings']) {
      const icon = screen.getByText(title).closest('button')?.querySelector('.k-icon')
      expect(icon).toHaveAttribute('data-emoji')
      expect(icon?.querySelector('svg')).toBeInTheDocument()
    }
  })
})
