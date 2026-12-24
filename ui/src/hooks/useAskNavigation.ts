import { useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAppDate } from '../context/DateContext'

/** Send a question to the Chat screen (used by the home ask box). Home is about today, so
 *  Chat starts from today too, whichever day the calendar was left on. */
export function useAskNavigation() {
  const navigate = useNavigate()
  const { clearDate } = useAppDate()
  return useCallback((question: string) => {
    if (!question.trim()) return
    clearDate()
    navigate('/chat', { state: { initialQuestion: question } })
  }, [navigate, clearDate])
}
