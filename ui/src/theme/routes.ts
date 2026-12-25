// Route table shared by the sidebar and the router. The screen's name is also its label
// and its icon (ui-kit/Icon.tsx).

export type ScreenName =
  | 'home' | 'chat' | 'journal' | 'blog' | 'timeline'
  | 'insights' | 'instructions' | 'plugins' | 'devices' | 'settings'

export interface AppRoute {
  to: string
  screen: ScreenName
  end?: boolean
  hasCalendar: boolean
  /** In the sidebar's "more" group, which starts closed. */
  inMore?: boolean
}

export const ROUTES: AppRoute[] = [
  { to: '/',              screen: 'home',         end: true, hasCalendar: false },
  { to: '/chat',          screen: 'chat',                    hasCalendar: true  },
  { to: '/journal',       screen: 'journal',                 hasCalendar: true  },
  { to: '/blog',          screen: 'blog',                    hasCalendar: true  },
  { to: '/timeline',      screen: 'timeline',                hasCalendar: true  },
  { to: '/insights',      screen: 'insights',                hasCalendar: true  },
  { to: '/instructions',  screen: 'instructions',            hasCalendar: false },
  { to: '/plugins',       screen: 'plugins',                 hasCalendar: false, inMore: true },
  { to: '/devices',       screen: 'devices',                 hasCalendar: false, inMore: true },
  { to: '/settings',      screen: 'settings',                hasCalendar: false, inMore: true },
]
