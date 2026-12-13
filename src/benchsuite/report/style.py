"""The look of every HTML page: one stylesheet, light and dark, no external files or scripts.

Colours: validated categorical slots for PCs (adjacent pairs distinguishable with colour
blindness) and a separate status set, always next to an icon and a word.
"""

CSS = """
:root { color-scheme: light dark; --page:#f9f9f9; --bg:#fff; --fg:#191919; --mut:#666;
  --line:#e7e7e7; --axis:#c2c2c2; --ring:rgba(11,11,11,.10); --code:#f1f1f1;
  --good:#0aac23; --warn:#fbb315; --crit:#dc3c3d; --info:#257de0; --up:#006c10; --down:#b3261e;
  --pc1:#257de0; --pc2:#f47230; --pc3:#00b894; --pc4:#f2a600; }
@media (prefers-color-scheme: dark) { :root { --page:#0b0b0b; --bg:#191919; --fg:#efefef;
  --mut:#9c9c9c; --line:#303030; --axis:#474747; --ring:rgba(255,255,255,.10); --code:#262626;
  --info:#338ced; --up:#53c556; --down:#ff8a80;
  --pc1:#338ced; --pc2:#e76624; --pc3:#00a888; --pc4:#d28e05; } }
* { box-sizing: border-box; }
body { font: 15px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif; margin: 0 auto;
  max-width: 1180px; padding: 28px 20px 60px; background: var(--page); color: var(--fg); }
h1 { font-size: 1.7rem; line-height: 1.25; margin: 0 0 4px; text-wrap: balance; }
h2 { font-size: 1.25rem; margin: 2.4rem 0 .8rem; }
h3 { margin: 1.4rem 0 .3rem; font-size: 1.05rem; }
p { max-width: 75ch; } .mut { color: var(--mut); } .small { font-size: .86rem; }
a { color: inherit; } code { font-size: .88em; background: var(--code); border-radius: 4px;
  padding: 1px 5px; overflow-wrap: anywhere; }
.card { background: var(--bg); border: 1px solid var(--ring); border-radius: 12px;
  padding: 16px 18px; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 210px), 1fr));
  gap: 12px; }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; margin: .4rem 0 1rem; font-size: .92rem; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line);
  vertical-align: top; }
th { color: var(--mut); font-weight: 600; }
td.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
details { margin: .3rem 0 .8rem; } summary { cursor: pointer; }
summary:focus-visible, a:focus-visible { outline: 2px solid var(--info); outline-offset: 2px; }
.better { color: var(--up); } .worse { color: var(--down); }
.st-failed { color: var(--down); font-weight: 700; } .st-ok { color: var(--up); }

.sev { display: inline-flex; align-items: center; gap: 6px; font-weight: 600; white-space: nowrap; }
.sev i { width: 17px; height: 17px; border-radius: 50%; display: grid; place-items: center;
  font: 700 11px/1 system-ui, sans-serif; color: #fff; }
.sev-critical i { background: var(--crit); } .sev-info i { background: var(--info); }
.sev-warning i { background: var(--warn); color: #0b0b0b; }
.sev-none i { background: var(--good); }

.hero { display: grid; gap: 12px; grid-template-columns: minmax(min(100%, 300px), 1.4fr) 2fr;
  margin: 20px 0 0; }
@media (max-width: 760px) { .hero { grid-template-columns: 1fr; } }
.big { font-size: 3.6rem; font-weight: 650; line-height: 1.05; letter-spacing: -.02em; }
.tile b { display: block; font-size: 1.7rem; line-height: 1.25; font-weight: 650; }
.tile .sev { margin-right: 12px; }

.bars { display: grid; gap: 14px; }
.row { display: grid; grid-template-columns: 170px 1fr; gap: 14px; align-items: center; }
@media (max-width: 620px) { .row { grid-template-columns: 1fr; gap: 4px; } }
.plot { position: relative; display: grid; gap: 2px; padding: 3px 0; }
.plot::after { content: ""; position: absolute; top: -7px; bottom: -7px; left: var(--ref);
  border-left: 1.5px dashed var(--mut); pointer-events: none; }
.bar { display: flex; align-items: center; gap: 8px; height: 16px; }
.bar i { height: 12px; min-width: 2px; border-radius: 0 4px 4px 0; }
.bar span { font-size: .85rem; font-variant-numeric: tabular-nums; background: var(--bg);
  position: relative; z-index: 1; padding: 0 3px; }
.legend { display: flex; flex-wrap: wrap; gap: 6px 18px; margin: 0 0 14px; font-size: .9rem; }
.legend span::before { content: ""; display: inline-block; width: 10px; height: 10px;
  border-radius: 3px; background: var(--c); margin-right: 7px; }
.legend .ref::before { width: 0; height: 13px; border-radius: 0; background: none;
  border-left: 1.5px dashed var(--mut); vertical-align: -2px; }

.problem { margin-bottom: 12px; } .problem h3 { margin: 4px 0 4px; font-size: 1.1rem; }
.problem ul { margin: .4rem 0; padding-left: 20px; } .problem li { margin: 5px 0; }
.problem ol li { margin: 8px 0; max-width: 78ch; }
.problem summary { font-weight: 600; padding: 4px 0; }
nav { display: flex; flex-wrap: wrap; gap: 8px; margin: 16px 0 0; }
nav a { text-decoration: none; border: 1px solid var(--ring); background: var(--bg);
  border-radius: 999px; padding: 5px 13px; font-size: .88rem; }
nav a:hover { border-color: var(--axis); }
@media print { body { background: #fff; max-width: none; } nav { display: none; }
  .card, tr { break-inside: avoid; } }
"""
