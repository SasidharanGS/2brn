/* 2brn app shell — fixed sidebar + topbar + routed content + right panels
   (calendar / debug) + boot splash + Tweaks. */
const { useState: useStateApp, useEffect: useEffectApp } = React;

const TWEAK_DEFAULTS = /*EDITMODE-BEGIN*/{
  "contrast": "normal",
  "hours": "bars",
  "accent": "muted red",
  "numbers": "regular",
  "splashOnLoad": true
}/*EDITMODE-END*/;

const CONTRAST_STRENGTH = { soft: "0.78", normal: "1", strong: "1.3" };
const CALENDAR_ROUTES = ["chat", "journal", "blog", "timeline", "insights"];

const SCREENS = {
  home: (go) => <Home onRoute={go} />,
  chat: () => <Chat />,
  journal: () => <Journal />,
  blog: () => <Blog />,
  timeline: () => <Timeline />,
  insights: () => <Insights />,
  instructions: () => <Instructions />,
  plugins: () => <Plugins />,
  settings: () => <Settings />,
};
const FILL_ROUTES = ["chat", "plugins", "timeline"];

function App() {
  const [t, setTweak] = useTweaks(TWEAK_DEFAULTS);
  const [route, setRoute] = useStateApp("home");
  const [entered, setEntered] = useStateApp(() => !TWEAK_DEFAULTS.splashOnLoad);
  const [calendarOpen, setCalendarOpen] = useStateApp(false);
  const [debugOpen, setDebugOpen] = useStateApp(false);

  useEffectApp(() => {
    document.documentElement.style.setProperty("--ramp-strength", CONTRAST_STRENGTH[t.contrast] || "1");
  }, [t.contrast]);

  useEffectApp(() => {
    if (t.accent === "off") document.documentElement.style.setProperty("--accent", "var(--muted)");
    else document.documentElement.style.removeProperty("--accent");
  }, [t.accent]);

  const showCalendar = CALENDAR_ROUTES.includes(route);
  const calOpen = showCalendar && calendarOpen;
  const go = (r) => { setRoute(r); if (!CALENDAR_ROUTES.includes(r)) setCalendarOpen(false); };

  const ctx = { density: t.hours, numbers: t.numbers, showTitles: true };

  return (
    <BrnCtx.Provider value={ctx}>
      {!entered && <Splash onEnter={() => setEntered(true)} />}

      <Sidebar route={route} onRoute={go}
        showCalendar={showCalendar} calendarOpen={calOpen} onToggleCalendar={() => setCalendarOpen((v) => !v)}
        debugOpen={debugOpen} onToggleDebug={() => setDebugOpen((v) => !v)} />

      <div className="brn-main">
        <TopBar />
        <div className="brn-row">
          <div className="brn-content" data-fill={FILL_ROUTES.includes(route)} key={route}>
            {(SCREENS[route] || SCREENS.home)(go)}
          </div>
          {calOpen && <CalendarPanel onClose={() => setCalendarOpen(false)} />}
          {debugOpen && <DebugPanel onClose={() => setDebugOpen(false)} />}
        </div>
      </div>

      <TweaksPanel>
        <TweakSection label="State encoding" />
        <TweakRadio label="Ramp contrast" value={t.contrast} options={["soft", "normal", "strong"]} onChange={(v) => setTweak("contrast", v)} />
        <TweakRadio label="Hour-of-day" value={t.hours} options={["bars", "blocks", "dots"]} onChange={(v) => setTweak("hours", v)} />
        <TweakSection label="Accent" />
        <TweakRadio label="Accent" value={t.accent} options={["muted red", "off"]} onChange={(v) => setTweak("accent", v)} />
        <TweakSection label="Type" />
        <TweakRadio label="Numbers" value={t.numbers} options={["light", "regular"]} onChange={(v) => setTweak("numbers", v)} />
        <TweakSection label="Boot" />
        <TweakToggle label="Splash on load" value={t.splashOnLoad} onChange={(v) => setTweak("splashOnLoad", v)} />
        <TweakButton label="Replay splash" onClick={() => setEntered(false)} />
      </TweaksPanel>
    </BrnCtx.Provider>
  );
}

ReactDOM.createRoot(document.getElementById("root")).render(<App />);
