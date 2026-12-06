import { useCalendarPanel } from '../../hooks/useCalendarPanel'
import { Icon, SectionLabel } from '../../ui-kit'

// The calendar side panel, for both skins: one month grid with the selected
// day, today, and greyed-out past days without recordings. The look comes from
// the .k-cal-* classes in ui-kit/kit.css (casing too, via --k-text-transform).

const MONTHS = [
  'January','February','March','April','May','June',
  'July','August','September','October','November','December',
]
const DAYS = ['Su','Mo','Tu','We','Th','Fr','Sa']

export default function CalendarPanel({ onClose }: { onClose: () => void }) {
  const {
    isChat, isActive,
    viewYear, viewMonth, cells,
    prevMonth, nextMonth, selectDay, goToToday,
    selectedDate, today, todayDate,
    selDay, isSelectedInView, isAtCurrentMonth,
    isEmptyDay,
    chatDateOverridden, setChatDateOverridden,
  } = useCalendarPanel()

  const now = new Date()
  const allDates = isChat && chatDateOverridden

  return (
    <aside className="k-side-panel k-cal" aria-label="Calendar">
      {/* Month navigator */}
      <div className="k-cal-nav">
        <button type="button" className="k-icon-btn" onClick={prevMonth} title="Previous month" aria-label="Previous month">
          <Icon name="chevronL" size={14} />
        </button>
        <button type="button" className="k-cal-title" onClick={goToToday} title="Go to today" aria-label="Go to today">
          {MONTHS[viewMonth]} {viewYear}
        </button>
        <button type="button" className="k-icon-btn" onClick={nextMonth} disabled={isAtCurrentMonth} title="Next month" aria-label="Next month">
          <Icon name="chevronR" size={14} />
        </button>
      </div>

      {/* Day grid */}
      <div className="k-cal-grid">
        {DAYS.map(d => <div key={d} className="k-cal-dow">{d}</div>)}
        {cells.map((day, i) => {
          if (!day) return <div key={`empty-${i}`} />
          const isFuture = new Date(viewYear, viewMonth, day) > todayDate
          const isToday = viewYear === now.getFullYear() && viewMonth === now.getMonth() && day === now.getDate()
          const isSelected = isActive && isSelectedInView && day === selDay
          // Past days without recordings are greyed out (still clickable).
          const isEmpty = !isFuture && !isToday && !isSelected && isEmptyDay(day)
          return (
            <button
              key={day} type="button" className="k-cal-day" onClick={() => selectDay(day)}
              disabled={!isActive || isFuture} aria-pressed={isSelected}
              data-today={isToday || undefined} data-empty={isEmpty || undefined} data-future={isFuture || undefined}
              title={isEmpty ? 'No recordings' : undefined}
            >
              {day}
            </button>
          )
        })}
      </div>

      {/* Viewing card */}
      <div className="k-cal-card">
        {isActive ? (
          <>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 3, minWidth: 0 }}>
              <SectionLabel>{allDates ? 'All dates' : 'Viewing'}</SectionLabel>
              <span className="k-cal-value" data-muted={allDates || undefined}>
                {allDates
                  ? 'No date filter'
                  : new Date(selectedDate + 'T00:00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })}
              </span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, flex: '0 0 auto' }}>
              {isChat && !chatDateOverridden && (
                <button type="button" className="k-cal-action" onClick={() => setChatDateOverridden(true)}
                  title="Remove date filter — search all history" aria-label="Remove date filter — search all history">
                  All dates
                </button>
              )}
              {allDates && (
                <button type="button" className="k-cal-action" onClick={() => setChatDateOverridden(false)}>Restore</button>
              )}
              {(!isChat || chatDateOverridden) && selectedDate !== today && (
                <button type="button" className="k-cal-action" onClick={goToToday}>Today</button>
              )}
              <button type="button" className="k-icon-btn" onClick={onClose} title="Close calendar" aria-label="Close calendar">
                <Icon name="close" size={12} />
              </button>
            </div>
          </>
        ) : (
          <>
            <p className="k-cal-hint">Navigate to a section to use the calendar</p>
            <button type="button" className="k-icon-btn" onClick={onClose} title="Close calendar" aria-label="Close calendar">
              <Icon name="close" size={12} />
            </button>
          </>
        )}
      </div>
    </aside>
  )
}
