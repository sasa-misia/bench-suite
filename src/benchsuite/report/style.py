"""The look of every HTML page: one stylesheet, light and dark, printable, no external files.

Colours: one series hue for the score bars (every bar is the same quantity, a score) and a
separate status set (good, warning, critical, info), always next to an icon and a word.
Values from the validated reference palette (dataviz skill); the dark steps are chosen for
the dark surface, not flipped.
"""

CSS = """
:root { color-scheme: light dark; --page:#f6f7f9; --bg:#fff; --fg:#191919; --mut:#666;
  --line:#e7e7e7; --soft:#f1f3f6; --ring:rgba(11,11,11,.09); --shadow:0 1px 2px rgba(0,0,0,.05);
  --track:#e9edf2; --good:#0aac23; --warn:#fbb315; --crit:#dc3c3d; --info:#257de0;
  --up:#0b5cad; --down:#a63c06; --tint:rgba(37,125,224,.07);
  --bar-up:#257de0; --bar-down:#f47230; --bar-same:#9a9a9a;
  --up-bg:rgba(37,125,224,.12); --down-bg:rgba(244,114,48,.14); --hero:linear-gradient(135deg,
  rgba(37,125,224,.10), rgba(0,184,148,.08)); }
@media (prefers-color-scheme: dark) { :root { --page:#0b0b0b; --bg:#191919; --fg:#efefef;
  --mut:#9c9c9c; --line:#303030; --soft:#242424; --ring:rgba(255,255,255,.09); --shadow:none;
  --track:#2c2c2c; --info:#338ced; --up:#7ab8ff; --down:#ff9a5c;
  --tint:rgba(51,140,237,.12); --bar-up:#338ced; --bar-down:#e76624; --bar-same:#6f6f6f;
  --up-bg:rgba(51,140,237,.18); --down-bg:rgba(231,102,36,.2); --hero:linear-gradient(135deg,
  rgba(51,140,237,.16), rgba(0,168,136,.10)); } }
* { box-sizing: border-box; }
body { font: 16px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif; margin: 0 auto;
  max-width: 1240px; padding: 28px 20px 60px; background: var(--page); color: var(--fg); }
h1 { font-size: 1.75rem; line-height: 1.2; margin: 0 0 4px; letter-spacing: -.01em; }
h2 { font-size: 1.3rem; margin: 2.6rem 0 .9rem; letter-spacing: -.005em; display: flex;
  align-items: center; gap: 10px; }
h2::before { content: ""; width: 6px; height: 1.1em; border-radius: 3px;
  background: linear-gradient(var(--bar-up), #00b894); }
h3 { margin: 0; font-size: 1.02rem; line-height: 1.3; }
h4 { margin: .6rem 0 .3rem; font-size: .88rem; color: var(--mut); font-weight: 600; }
p { max-width: 80ch; margin: .4rem 0; } .mut { color: var(--mut); } .small { font-size: .86rem; }
a { color: inherit; } ul, ol { margin: .3rem 0; padding-left: 20px; } li { margin: 3px 0; }
code { font-size: .86em; background: var(--soft); border-radius: 5px; padding: 1px 5px;
  overflow-wrap: anywhere; }
.card { background: var(--bg); border: 1px solid var(--ring); border-radius: 14px;
  padding: 16px 18px; box-shadow: var(--shadow); }
.scroll { overflow-x: auto; }
[id] { scroll-margin-top: 110px; }
header.top { margin-bottom: 18px; } header.top p { margin: 2px 0; }
footer { margin-top: 2.4rem; max-width: 90ch; }

/* tables */
table { border-collapse: collapse; width: 100%; margin: .5rem 0; font-size: .9rem; }
th, td { text-align: left; padding: 7px 9px; border-bottom: 1px solid var(--line);
  vertical-align: top; }
thead th { color: var(--mut); font-weight: 600; font-size: .78rem; text-transform: uppercase;
  letter-spacing: .03em; border-bottom-width: 2px; }
td.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
tbody tr:last-child td, tbody tr:last-child th { border-bottom: 0; }
.better { color: var(--up); font-weight: 600; } .worse { color: var(--down); font-weight: 600; }

/* folds: closed on screen, open on paper */
details { margin: .5rem 0 0; }
summary { cursor: pointer; color: var(--mut); font-size: .88rem; font-weight: 600;
  list-style: none; display: inline-flex; align-items: center; gap: 6px; }
summary::-webkit-details-marker { display: none; }
summary::before { content: "▸"; transition: transform .15s; display: inline-block; }
details[open] > summary::before { transform: rotate(90deg); }
details > div { padding: 8px 0 2px; }
summary:focus-visible, a:focus-visible { outline: 2px solid var(--info); outline-offset: 2px; }
details.minor > summary, details.note > summary { font-size: .95rem; }

/* chips and severity marks: an icon and a word, never colour alone */
.chips, .badges { display: flex; flex-wrap: wrap; gap: 6px; }
.chip { display: inline-flex; align-items: center; gap: 5px; border-radius: 999px;
  padding: 2px 10px 2px 5px; font-size: .8rem; font-weight: 600; background: var(--soft);
  white-space: nowrap; }
.chip i { font: 700 10px/1 system-ui, sans-serif; width: 16px; height: 16px; border-radius: 50%;
  display: grid; place-items: center; font-style: normal; color: #fff; background: var(--mut); }
.chip-good i { background: var(--good); } .chip-warn i { background: var(--warn); color: #0b0b0b; }
.chip-crit i { background: var(--crit); } .chip-up i { background: var(--bar-up); }
.chip-down i { background: var(--bar-down); } .chip-info i, .chip-ref i { background: var(--info); }
.sev { display: inline-flex; align-items: center; gap: 6px; font-weight: 650; white-space: nowrap;
  margin-right: 10px; }
.sev i { width: 17px; height: 17px; border-radius: 50%; display: grid; place-items: center;
  font: 700 11px/1 system-ui, sans-serif; color: #fff; font-style: normal; }
.sev-critical i { background: var(--crit); } .sev-info i { background: var(--info); }
.sev-warning i { background: var(--warn); color: #0b0b0b; } .sev-none i { background: var(--good); }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }

/* hero and PC cards */
.hero { display: grid; gap: 14px; grid-template-columns: minmax(240px, 1fr) 2.2fr; }
@media (max-width: 820px) { .hero { grid-template-columns: 1fr; } }
.big { font-size: 3.4rem; font-weight: 700; line-height: 1.05; letter-spacing: -.03em;
  font-variant-numeric: tabular-nums; display: block; }
.score-card { background: var(--hero), var(--bg); }
.score-card .chips { margin: 8px 0 0; }
.edge-critical { border-top: 4px solid var(--crit); } .edge-warning { border-top: 4px solid var(--warn); }
.edge-none { border-top: 4px solid var(--good); } .edge-info { border-top: 4px solid var(--info); }
.problem.edge-critical, .problem.edge-warning, .problem.edge-info { border-top-width: 1px;
  border-top-color: var(--ring); border-left: 5px solid; }
.problem.edge-critical { border-left-color: var(--crit); }
.problem.edge-warning { border-left-color: var(--warn); }
.problem.edge-info { border-left-color: var(--info); }
.pcs { display: grid; gap: 14px;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 320px), 1fr)); }
.pc { display: flex; flex-direction: column; gap: 10px; }
.pc-head { display: flex; justify-content: space-between; gap: 8px; align-items: flex-start; }
.pc-score .big { font-size: 2.6rem; }
dl.hw { display: grid; grid-template-columns: auto 1fr; gap: 3px 12px; margin: 0;
  font-size: .88rem; }
dl.hw dt { color: var(--mut); } dl.hw dd { margin: 0; }
.pc-problems { border-top: 1px solid var(--line); padding-top: 8px; font-size: .9rem; }
ul.top { list-style: none; padding: 0; margin: 6px 0 0; } ul.top .sev { margin-right: 4px; }

/* uses: one card per use */
.uses { display: grid; gap: 12px;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 165px), 1fr)); }
.use h3 { margin-bottom: 8px; } .use p { margin: 8px 0 0; }

/* scores: one ranking of the overall score, then modules as tinted numbers */
.ranking { display: grid; gap: 10px; margin-bottom: 12px; }
.rank-row { display: grid; grid-template-columns: minmax(180px, 260px) 1fr 70px; gap: 14px;
  align-items: center; padding: 4px 6px; border-radius: 10px; }
.rank-row > div:first-child { display: grid; }
.rank-row.this { background: var(--tint); }
@media (max-width: 640px) { .rank-row { grid-template-columns: 1fr 60px; }
  .rank-row > div:first-child { grid-column: 1 / -1; } }
.rank-bar { position: relative; height: 14px; background: var(--track); border-radius: 7px; }
.rank-bar i { position: absolute; inset: 0 auto 0 0; width: var(--w); border-radius: 7px;
  background: var(--bar-same); }
.rank-bar.up i { background: var(--bar-up); } .rank-bar.down i { background: var(--bar-down); }
.rank-bar::after { content: ""; position: absolute; top: -4px; bottom: -4px; left: var(--ref);
  border-left: 2px dashed var(--mut); }
.rank-num { font-size: 1.35rem; font-variant-numeric: tabular-nums; text-align: right; }
.arrow { font-size: .68rem; margin-left: 3px; color: var(--mut); font-weight: 400; }
.who { display: inline-flex; flex-wrap: wrap; gap: 6px; align-items: center; font-weight: 650; }
.who a { text-decoration: none; }
.matrix { padding: 4px 8px; }
.matrix table { font-size: .95rem; }
.matrix th[scope=row] { white-space: nowrap; } .matrix .who { flex-wrap: nowrap; }
.matrix th.aside { font-style: italic; }
.matrix td { text-align: center; font-variant-numeric: tabular-nums; border-left: 3px solid var(--bg);
  border-radius: 6px; }
.matrix td.up { background: var(--up-bg); } .matrix td.down { background: var(--down-bg); }
.matrix td.na { color: var(--mut); }
.matrix tr.this th { color: var(--info); }

/* problems */
.problems { display: grid; gap: 12px; }
.problem-head { display: flex; flex-wrap: wrap; gap: 6px; align-items: center;
  margin-bottom: 4px; }
ul.facts { margin: 6px 0 0; } ol.steps li { margin: 7px 0; max-width: 80ch; }

/* tests: one row each, opened for the details */
.tests { padding: 4px 6px; }
details.test { margin: 0; border-bottom: 1px solid var(--line); }
details.test:last-child { border-bottom: 0; }
details.test > summary { display: grid; grid-template-columns: 16px minmax(200px, 1.2fr) 2fr 64px;
  gap: 12px; align-items: center; color: var(--fg); font-weight: 400; font-size: .95rem;
  padding: 10px 8px; border-radius: 8px; }
details.test > summary:hover { background: var(--soft); }
details.test > div { padding: 4px 8px 14px 36px; }
@media (max-width: 760px) { details.test > summary { grid-template-columns: 16px 1fr 64px; }
  .t-vals { grid-column: 2 / -1; } }
.t-name { font-weight: 650; display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.t-vals { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.kvi { display: grid; min-width: 0; } .kvi small { color: var(--mut); font-size: .74rem;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.kvi b { font-weight: 600; font-variant-numeric: tabular-nums; }
.score-badge { justify-self: end; font-weight: 700; font-variant-numeric: tabular-nums;
  border-radius: 8px; padding: 2px 8px; background: var(--soft); font-size: .95rem; }
.score-badge.up { background: var(--up-bg); } .score-badge.down { background: var(--down-bg); }
.score-badge.na { color: var(--mut); background: none; }
.score-badge i { font-style: normal; font-size: .66rem; margin-left: 3px; color: var(--mut); }
h2 .score-badge { font-size: 1rem; }
.bench-head { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px;
  align-items: center; }
dl.kv { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 8px;
  margin: 8px 0; }
dl.kv div { background: var(--soft); border-radius: 8px; padding: 6px 10px; }
dl.kv dt { color: var(--mut); font-size: .76rem; }
dl.kv dd { margin: 0; font-size: .9rem; overflow-wrap: anywhere; }
.state-note { border-left: 3px solid var(--warn); padding: 4px 10px; margin: 8px 0; }
ul.notes li { margin: 5px 0; max-width: 100ch; }
.versus { margin-bottom: 12px; }
.versus .cols { display: grid; gap: 4px 24px;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 1fr)); }
ul.deltas { list-style: none; padding: 0; font-size: .92rem; }
ul.deltas li { display: grid; padding: 7px 0; border-bottom: 1px solid var(--line); }
ul.deltas li:last-child { border-bottom: 0; } .d-what { font-weight: 600; }
.d-val { font-variant-numeric: tabular-nums; }
.pill { display: inline-block; border-radius: 999px; padding: 0 8px; font-size: .82rem;
  margin-left: 4px; } .pill.better { background: var(--up-bg); color: var(--up); } .pill.worse { background: var(--down-bg); }
.gaps li { margin: 6px 0; } .gaps .chips { margin-top: 4px; }

nav.toc { display: flex; flex-wrap: wrap; gap: 8px; margin: 18px 0 0; position: sticky; top: 0;
  z-index: 2; padding: 8px 0; background: var(--page); }
nav.toc a { text-decoration: none; border: 1px solid var(--ring); background: var(--bg);
  border-radius: 999px; padding: 4px 12px; font-size: .85rem; }
nav.toc a:hover { border-color: var(--mut); }

@media print { :root { color-scheme: light; --page:#fff; --bg:#fff; --fg:#191919; --mut:#666;
  --line:#e7e7e7; --soft:#f1f3f6; --track:#e9edf2; --up:#0b5cad; --down:#a63c06;
  --bar-up:#257de0; --bar-down:#f47230; --bar-same:#9a9a9a; --up-bg:rgba(37,125,224,.12);
  --down-bg:rgba(244,114,48,.14); --tint:rgba(37,125,224,.07); }
  body { background: #fff; max-width: none; } nav.toc { display: none; }
  .card { box-shadow: none; } .pc, .problem, .rank-row, details.test { break-inside: avoid; }
  details::details-content { content-visibility: visible; display: block; }
  summary::before { content: ""; } }
"""
