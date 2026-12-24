import type { ComponentType } from 'react'
import type { ScreenName } from './routes'
import Home from '../screens/Home'
import Journal from '../screens/Journal'
import Blog from '../screens/Blog'
import Instructions from '../screens/Instructions'
import Chat from '../screens/Chat'
import Devices from '../screens/Devices'
import Timeline from '../screens/Timeline'
import Insights from '../screens/Insights'
import Settings from '../screens/Settings'
import Plugins from '../screens/Plugins'

/** Every screen is one component; the themes only restyle it. */
export const SCREENS: Record<ScreenName, ComponentType> = {
  home: Home,
  chat: Chat,
  journal: Journal,
  blog: Blog,
  timeline: Timeline,
  insights: Insights,
  instructions: Instructions,
  plugins: Plugins,
  devices: Devices,
  settings: Settings,
}
