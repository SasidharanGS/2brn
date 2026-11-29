/* 2brn sample data — mirrors the real app screens (tue · 9 june 2026).
   State is encoded by INTENSITY (ink level 0–4); category is neutral + label.
   The one functional accent (muted red) is reserved for live / important cues. */
(function () {
  // productivity / activity states → intensity level (0 faint … 4 deepest)
  const STATE = {
    deep_work: 4, focused: 4, productive: 3,
    meeting: 2, "in-meeting": 2, communication: 2,
    chilling: 1, distracted: 1, procrastinating: 1,
    idle: 0,
  };
  const stateLevel = (s) => (STATE[s] != null ? STATE[s] : 1);

  // persistent top-bar status
  const status = { now: "deep_work", top: "coding", focused: 33, capturing: 42 };

  const today = "tuesday, 9 june 2026";
  const viewing = { day: 9, month: "jun", year: 2026, label: "9 jun 2026" };

  // filter taxonomies (timeline)
  const CATEGORIES = ["coding", "research", "communication", "creative", "learning", "admin", "play", "other"];
  const STATES = ["productive", "focused", "chilling", "procrastinating", "distracted", "meeting", "idle"];

  // timeline — a full captured day (tue · 9 jun 2026), ascending by hour.
  // `h` is the 24h hour used to group + scroll; time/ampm is the display label.
  const activities = [
    { h: 7,  time: "07:12", ampm: "am", title: "reviewing yesterday's pull requests", category: "coding", state: "productive" },
    { h: 7,  time: "07:53", ampm: "am", title: "writing tests for the daemon module", category: "coding", state: "deep_work" },
    { h: 8,  time: "08:30", ampm: "am", title: "reading electron + vite documentation", category: "research", state: "productive" },
    { h: 9,  time: "09:20", ampm: "am", title: "slack catch-up with the team", category: "communication", state: "meeting" },
    { h: 9,  time: "09:53", ampm: "am", title: "working on the 2brn ui", category: "coding", state: "deep_work" },
    { h: 10, time: "10:40", ampm: "am", title: "implementing the screenshot export", category: "coding", state: "deep_work" },
    { h: 11, time: "11:15", ampm: "am", title: "debugging headless capture", category: "coding", state: "focused" },
    { h: 12, time: "12:05", ampm: "pm", title: "lunch break", category: "other", state: "chilling" },
    { h: 13, time: "01:10", ampm: "pm", title: "design sync", category: "communication", state: "meeting" },
    { h: 14, time: "02:00", ampm: "pm", title: "refactoring the capture daemon", category: "coding", state: "deep_work" },
    { h: 15, time: "03:30", ampm: "pm", title: "answering emails", category: "communication", state: "distracted" },
    { h: 16, time: "04:20", ampm: "pm", title: "prototyping the plugin system", category: "creative", state: "productive" },
    { h: 17, time: "05:10", ampm: "pm", title: "writing the daily blog draft", category: "creative", state: "productive" },
  ];

  // insights · day
  const insights = {
    byCategory: [
      { name: "coding", pct: 66.7 },
      { name: "research", pct: 13.4 },
      { name: "communication", pct: 10.2 },
      { name: "other", pct: 9.7 },
    ],
    split: [
      { name: "deep_work", pct: 45, level: 4 },
      { name: "productive", pct: 33, level: 3 },
      { name: "distracted", pct: 16, level: 1 },
      { name: "idle", pct: 6, level: 0 },
    ],
    topApps: [
      { name: "visual studio code", pct: 57.1 },
      { name: "terminal", pct: 23.8 },
      { name: "safari", pct: 14.3 },
      { name: "slack", pct: 4.8 },
    ],
    // hour-of-day 00..23 — activity intensity (0–4)
    hours: [0,0,0,0,0,0,0,1,2,3,4,3,3,2,3,4,4,3,2,1,0,0,0,0],
    vsAverage: [
      { label: "tracked", today: "2.0h", avg: "3.4h", delta: -41 },
      { label: "focus ratio", today: "33%", avg: "58%", delta: -25 },
      { label: "deep blocks", today: "2", avg: "4", delta: -50 },
    ],
    recurring: [
      { title: "working on the 2brn ui", count: 14 },
      { title: "reading documentation", count: 9 },
      { title: "writing tests", count: 6 },
      { title: "slack catch-up", count: 4 },
    ],
  };

  // journal — daily at 22:00 (verbatim shape from screen)
  const journal = {
    schedule: "22:00",
    date: "2026-06-09",
    paragraphs: [
      "today was a productive day focused on the 2brn project. spent most of the morning implementing the screenshot export feature using playwright. the work required understanding the electron + vite dev server setup and how to mock api responses for headless capture.",
    ],
    highlights: [
      "implemented playwright-based screenshot script",
      "mocked all daemon api endpoints",
      "captured all 9 sections in both light and dark themes",
    ],
    tomorrow: [
      "review generated screenshots",
      "share with design team for feedback",
    ],
  };

  // blog — daily at 23:00
  const blog = {
    schedule: "23:00",
    title: "building a local-first second brain",
    sections: [
      { h: null, p: "i've been working on 2brn, a desktop app that continuously captures your screen, runs ocr, and uses ai to build a rich activity history — all stored locally." },
      { h: "why local-first?", p: "privacy matters. your screen captures contain sensitive information: code, emails, documents. by keeping everything on-device with aes-256-gcm encryption, you own your data completely." },
      { h: "the architecture", p: "the system has two main components: a fastapi daemon that handles capture and inference, and an electron/react ui for exploration. they communicate over a loopback http api on port 7842." },
      { h: "what's next", p: "i'm working on a plugin system that lets mcp servers react to your activity in real time. stay tuned!" },
    ],
  };

  // chat — grounded canned replies
  const suggestedPrompts = [
    "what did i work on this morning?",
    "how focused was i today?",
    "summarise my day so far",
  ];
  const cannedReplies = [
    { match: /morning|work|today/i, text: "this morning was heads-down on the 2brn project. you started at 7:53 writing tests for the daemon module, read documentation around 8:53, and by 9:53 you were building the 2brn ui. two deep-work blocks, one productive stretch." },
    { match: /focus|productiv/i, text: "you're at a 33% focus ratio today — below your 58% average. the deep_work you've logged is solid, but the day is young and there's been some distraction. the afternoon is where you tend to recover." },
    { match: /summar|day/i, text: "so far: tests for the daemon, a documentation read, and ui work — all coding and research, all before 10am. top app is vs code at 57%. want me to write the journal entry?" },
  ];
  const fallbackReply = "i pulled what i have from today — mostly coding in vs code and terminal, a documentation read, and the 2brn ui work. ask me about your morning, your focus, or this week and i'll be more precise.";

  // calendar — june 2026 grid (sun-first). 1 = mon. june 1 2026 is a monday.
  const calendar = {
    monthLabel: "jun 2026",
    weekdays: ["su", "mo", "tu", "we", "th", "fr", "sa"],
    // leading blank (june 1 = monday → 1 blank for sunday col)
    cells: [null,1,2,3,4,5,6, 7,8,9,10,11,12,13, 14,15,16,17,18,19,20, 21,22,23,24,25,26,27, 28,29,30],
    selected: 9,
    today: 9,
    hasData: { 7:true, 8:true, 9:true }, // days with captures
  };

  window.BRN = {
    STATE, stateLevel, status, today, viewing,
    CATEGORIES, STATES, activities, insights, journal, blog,
    suggestedPrompts, cannedReplies, fallbackReply, calendar,
  };
})();
