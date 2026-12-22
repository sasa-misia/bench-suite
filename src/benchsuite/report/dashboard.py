"""The top of the run report: score, this PC and its problems, then every PC's scores side by side.

Plain HTML and CSS, no scripts: the file opens anywhere, also offline and from a USB drive.
"""

from __future__ import annotations

from collections.abc import Sequence

from benchsuite.core.i18n import T, Text
from benchsuite.core.registry import DomainKind, Registry
from benchsuite.core.results import RunRecord
from benchsuite.report import pcs, state
from benchsuite.report.blocks import chip, esc, fold, tr
from benchsuite.report.matrix import (
    Entry,
    different_tests,
    legend,
    matrix_markdown,
    measured,
    ranking,
    score_matrix,
)
from benchsuite.report.peers import Peers
from benchsuite.report.score import Scores, scores


def t(key: str, **params: object) -> str:
    return esc(tr(T(key, **params)))


def run_name(record: RunRecord) -> str:
    return record.meta.label or record.meta.run_id


def run_names(records: list[RunRecord]) -> list[str]:
    """One name per run, never twice the same: the label, then the PC when labels repeat
    ("before" on three PCs), then the run id when the PC repeats too."""
    names = [run_name(r) for r in records]
    if len(set(names)) < len(names):
        names = [f"{n} · {r.meta.host}" for n, r in zip(names, records, strict=True)]
    if len(set(names)) < len(names):
        names = [f"{n} · {r.meta.run_id}" for n, r in zip(names, records, strict=True)]
    return names


def entry_note(record: RunRecord) -> str:
    """What tells a row apart: the run and the CPU."""
    cpu = pcs.summary(record).cpu
    return " · ".join(x for x in (run_name(record), cpu) if x)


def is_same(a: RunRecord, b: RunRecord) -> bool:
    return a.path.resolve() == b.path.resolve()


def entries(record: RunRecord, peers: Peers, reg: Registry) -> list[Entry]:
    """The reference first (100 by definition, where it measured), then this run, then one run
    of each other PC. Empty without a reference: no score is invented."""
    ref = peers.reference
    if ref is None:
        return []
    runs = [(ref, "ref")]
    if not is_same(ref, record):
        runs.append((record, "this"))
    runs += [(o, "") for o in peers.others if not is_same(o, ref)]  # the reference is first
    return [
        Entry(r.meta.host, entry_note(r), scores(ref, r, reg), role, measured=measured(r))
        for r, role in runs
    ]


def own_scores(record: RunRecord, peers: Peers, reg: Registry) -> Scores | None:
    return None if peers.reference is None else scores(peers.reference, record, reg)


# --- hero --------------------------------------------------------------------------------------


def hero(record: RunRecord, peers: Peers, own: Scores | None) -> str:
    """The score with what it means, next to the card of this PC."""
    summary = pcs.summary(record)
    tests = chip(tr(T("pc.tests", ok=summary.ok, total=summary.tests)))
    this = pcs.card(summary, "", [tests], "this-pc")
    return f'<section class="hero">{_score_card(record, peers, own)}{this}</section>'


def _score_card(record: RunRecord, peers: Peers, own: Scores | None) -> str:
    ref = peers.reference
    notes: list[Text] = []
    warnings = "" if ref is None else state.notes_html(state.notes(ref, record))
    if ref is None:
        number, line = '<div class="big mut">—</div>', esc(tr(_no_reference(peers)))
    elif own is None or own.overall is None:
        number, line = '<div class="big mut">—</div>', esc(tr(why_not_scored(own)))
    else:
        number = f'<div class="big">{own.overall:.0f}</div>'
        if is_same(ref, record):
            line = t("dashboard.is_reference")
        else:
            line = t(
                "dashboard.versus",
                name=f"{ref.meta.host} ({run_name(ref)})",
                metrics=own.metrics,
                tests=own.tests,
                total=own.tests_total,
            )
        notes = score_notes(peers, own)
    chips = "".join(chip(tr(n), "warn") for n in notes)
    how = fold(t("dashboard.how_to_read"), f'<p class="small">{t("dashboard.score_legend")}</p>')
    return (
        f'<div class="card score-card"><span class="mut">{t("dashboard.score")}</span>{number}'
        f'<p class="small">{line}</p><div class="chips">{chips}</div>{warnings}{how}</div>'
    )


def score_notes(peers: Peers, own: Scores) -> list[Text]:
    """What limits the score, each in a few words (the tests are listed under the grid)."""
    notes: list[Text] = []
    if own.not_comparable:
        notes.append(T("dashboard.excluded_short", count=len(own.not_comparable)))
    if peers.reference is not None and (busy := pcs.summary(peers.reference).busy):
        notes.append(T("dashboard.reference_busy_short", count=busy))
    return notes


def why_not_scored(own: Scores | None) -> Text:
    if own is not None and own.not_shared:
        return T("dashboard.none_shared")
    if own is not None and own.domains:
        return T("dashboard.only_outside_overall")
    if own is not None and own.not_comparable:
        return excluded(own)
    return T("dashboard.not_scored")


def excluded(own: Scores) -> Text:
    """Tests left out of the score, with the reason."""
    items = [f"{n.bench_id} ({tr(n.reason)})" for n in own.not_comparable]
    return T("dashboard.excluded", count=len(items), items=items)


def _no_reference(peers: Peers) -> Text:
    if peers.missing:
        return T("dashboard.reference_missing", run=peers.missing)
    return T("dashboard.no_reference")


# --- score grid --------------------------------------------------------------------------------


def unreadable_html(unreadable: Sequence[str]) -> str:
    """Runs that could not be read: counted in one line, the list folded."""
    if not unreadable:
        return ""
    items = "".join(f"<li><code>{esc(u)}</code></li>" for u in unreadable)
    title = t("dashboard.unreadable", count=len(unreadable))
    return fold(title, f'<ul class="small">{items}</ul>', "note")


def performance_section(record: RunRecord, peers: Peers, reg: Registry, items: list[Entry]) -> str:
    kinds = {d.id: d.kind for d in reg.domains}
    if not any(kinds.get(r.domain) is not DomainKind.STATE and r.metrics for r in record.results):
        return ""  # a scan of the PC's state has no performance to show
    title = f'<h2 id="scores">{t("dashboard.by_module")}</h2>'
    if peers.reference is None:
        return f'{title}<p class="mut">{esc(tr(_no_reference(peers)))}</p>'
    notes = []
    if (warning := different_tests(items)) is not None:
        notes.append(f'<p class="small mut">{esc(tr(warning))}</p>')
    own = own_scores(record, peers, reg)
    if own is not None and own.not_comparable:
        notes.append(f'<p class="small mut">{esc(tr(excluded(own)))}</p>')
    if peers.left_out:
        notes.append(f'<p class="small mut">{t("dashboard.left_out", count=peers.left_out)}</p>')
    key = f'<p class="small mut">{esc(tr(legend()))}</p>'
    charts = ranking(items) + score_matrix(items, reg)
    return title + charts + key + "".join(notes) + unreadable_html(peers.unreadable)


def score_markdown(record: RunRecord, peers: Peers, reg: Registry) -> list[str]:
    """The overall score never stands alone: it comes with the modules and its limits."""
    if peers.reference is None:
        return ["", tr(_no_reference(peers))]
    own = own_scores(record, peers, reg)
    out = []
    if own is None or own.overall is None:
        out += ["", tr(why_not_scored(own))]
    else:
        line = T("dashboard.score_line", score=own.overall, name=run_name(peers.reference))
        out += ["", tr(line), "", tr(pcs.coverage(own))]
        if own.not_comparable:
            out += ["", tr(excluded(own))]
    out += [f"\n> {tr(n)}" for n in state.notes(peers.reference, record)]
    items = entries(record, peers, reg)
    if (warning := different_tests(items)) is not None:
        out += ["", tr(warning)]
    table = matrix_markdown(items, reg)
    if table:
        out += ["", table, "", tr(legend())]
    if busy := pcs.summary(peers.reference).busy:
        out += ["", tr(T("dashboard.reference_busy", count=busy))]
    if peers.left_out:
        out += ["", tr(T("dashboard.left_out", count=peers.left_out))]
    if peers.unreadable:
        out += ["", tr(T("dashboard.unreadable", count=len(peers.unreadable)))]
        out += [f"- `{u}`" for u in peers.unreadable]
    return out
