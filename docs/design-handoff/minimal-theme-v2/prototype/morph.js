/* 2brn splash morph — adapted from the portfolio hero.
   Renders a short statement as flickering character cells; accent
   (uppercase) words flicker slower; within FREEZE_RADIUS of the
   cursor cells freeze to full opacity. Vanilla JS, no deps.
   Lines are configurable via initBrnMorph(canvas, lines). */
(function () {
  const DEFAULT_LINES = ["everything you SAW,", "everything you DID,", "remembered for YOU."];
  const FREEZE_RADIUS = 90;
  const FLICKER_RATE = 400;
  const ACCENT_FLICKER_RATE = 800;
  const POOL = "abcdefghijklmnopqrstuvwxyz".split("");
  const POOL_UP = "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("");

  function rand(arr) { return arr[(Math.random() * arr.length) | 0]; }

  window.initBrnMorph = function (canvas, lines) {
    const LINES = lines && lines.length ? lines : DEFAULT_LINES;
    const ctx = canvas.getContext("2d");
    let cells = [];
    let fontSize = 48, cellW = 30, lineH = 64, originX = 0, originY = 0;
    let raf = 0;
    const mouse = { x: -99999, y: -99999, inside: false };

    function cssVar(name) {
      return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    }

    function build() {
      const dpr = window.devicePixelRatio || 1;
      const rect = canvas.getBoundingClientRect();
      canvas.width = Math.max(1, rect.width * dpr);
      canvas.height = Math.max(1, rect.height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      const maxLen = Math.max.apply(null, LINES.map((l) => l.length));
      fontSize = Math.max(16, Math.min(64, (rect.width * 0.9) / (maxLen * 0.6)));
      cellW = fontSize * 0.6;
      lineH = fontSize * 1.32;

      const blockW = maxLen * cellW;
      const blockH = LINES.length * lineH;
      originX = (rect.width - blockW) / 2;
      originY = (rect.height - blockH) / 2 + fontSize * 0.8;

      cells = [];
      LINES.forEach((line, li) => {
        for (let ci = 0; ci < line.length; ci++) {
          const ch = line[ci];
          if (ch === " ") continue;
          const isAccent = ch >= "A" && ch <= "Z";
          cells.push({
            target: ch,
            isAccent,
            x: originX + ci * cellW + cellW / 2,
            y: originY + li * lineH,
            display: rand(isAccent ? POOL_UP : POOL),
            last: 0,
          });
        }
      });
    }

    function render(t) {
      const fg = cssVar("--fg") || "#181818";
      const rect = canvas.getBoundingClientRect();
      ctx.clearRect(0, 0, rect.width, rect.height);
      ctx.textAlign = "center";
      ctx.textBaseline = "alphabetic";

      for (const c of cells) {
        const rate = c.isAccent ? ACCENT_FLICKER_RATE : FLICKER_RATE;
        const dist = mouse.inside ? Math.hypot(mouse.x - c.x, mouse.y - c.y) : Infinity;
        const frozen = dist < FREEZE_RADIUS;

        if (frozen) {
          c.display = c.target;
        } else if (t - c.last > rate) {
          c.last = t;
          c.display = Math.random() < 0.5 ? rand(c.isAccent ? POOL_UP : POOL) : c.target;
        }

        let alpha;
        if (frozen) alpha = 1;
        else if (c.isAccent) alpha = 0.7;
        else alpha = 0.34;

        ctx.globalAlpha = alpha;
        ctx.fillStyle = fg;
        ctx.font = (c.isAccent ? "400 " : "300 ") + fontSize + "px Inter, sans-serif";
        ctx.fillText(c.display, c.x, c.y);
      }
      ctx.globalAlpha = 1;
    }

    function frame(t) {
      render(t);
      raf = requestAnimationFrame(frame);
    }

    function onMove(e) {
      const rect = canvas.getBoundingClientRect();
      mouse.x = e.clientX - rect.left;
      mouse.y = e.clientY - rect.top;
      mouse.inside = true;
    }
    function onLeave() { mouse.inside = false; }

    canvas.addEventListener("mousemove", onMove);
    canvas.addEventListener("mouseleave", onLeave);
    window.addEventListener("resize", build);

    build();
    frame(performance.now());

    // return a teardown handle
    return function stop() { cancelAnimationFrame(raf); window.removeEventListener("resize", build); };
  };
})();
