/* Splash — the signature canvas morph, reused as the boot / empty moment.
   the statement flickers; cells freeze to full opacity near the cursor.
   click anywhere (or wait) to enter. */
const { useEffect: useEffectSplash, useRef: useRefSplash, useState: useStateSplash } = React;

const SPLASH_LINES = ["everything you SAW,", "everything you DID,", "remembered for YOU."];

const Splash = ({ onEnter, autoMs = 2600 }) => {
  const ref = useRefSplash(null);
  const [leaving, setLeaving] = useStateSplash(false);

  useEffectSplash(() => {
    let stop = null;
    if (ref.current && window.initBrnMorph) stop = window.initBrnMorph(ref.current, SPLASH_LINES);
    const t = autoMs ? setTimeout(exit, autoMs) : null;
    return () => { if (stop) stop(); if (t) clearTimeout(t); };
    // eslint-disable-next-line
  }, []);

  const exit = () => {
    setLeaving(true);
    setTimeout(() => onEnter && onEnter(), 420);
  };

  return (
    <div onClick={exit}
      style={{ position: "fixed", inset: 0, zIndex: 50, background: "var(--bg)", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", cursor: "crosshair", opacity: leaving ? 0 : 1, transition: "opacity 0.4s ease" }}>
      <canvas ref={ref} style={{ width: "min(760px, 86vw)", height: "min(300px, 40vh)", display: "block" }} />
      <div style={{ position: "absolute", bottom: "var(--space-lg)", left: 0, right: 0, textAlign: "center" }}>
        <span style={{ fontSize: "var(--text-2xs)", letterSpacing: "var(--tracking-label)", color: "var(--muted)", fontWeight: 300 }}>2brn · second brain — click to enter</span>
      </div>
    </div>
  );
};

Object.assign(window, { Splash });
