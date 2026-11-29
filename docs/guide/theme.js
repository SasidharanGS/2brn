// 2brn guide — light / dark / system theme toggle. Remembers the choice per browser.
(() => {
  const KEY = '2brn-guide-theme'
  const root = document.documentElement
  const order = ['system', 'light', 'dark']
  const label = { system: 'Theme: auto', light: 'Theme: light', dark: 'Theme: dark' }

  const read = () => {
    try {
      return localStorage.getItem(KEY) || 'system'
    } catch {
      return 'system'
    }
  }
  const write = (value) => {
    try {
      localStorage.setItem(KEY, value)
    } catch {
      // storage unavailable (private window, blocked site data): the toggle still works
    }
  }
  const apply = (value) => {
    if (value === 'system') root.removeAttribute('data-theme')
    else root.setAttribute('data-theme', value)
    const btn = document.querySelector('.theme-toggle')
    if (btn) btn.textContent = label[value]
  }

  apply(read())
  document.addEventListener('DOMContentLoaded', () => {
    const btn = document.querySelector('.theme-toggle')
    if (!btn) return
    apply(read())
    btn.addEventListener('click', () => {
      const next = order[(order.indexOf(read()) + 1) % order.length]
      write(next)
      apply(next)
    })
  })
})()
