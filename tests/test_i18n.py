"""Localisation guard: catalogs complete and consistent, keys used in code exist, no Italian
text in code (docs/i18n.md)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from benchsuite.core import i18n, registry
from benchsuite.core.i18n import T, catalog, placeholders, render
from benchsuite.core.model import Level, Severity, Status
from benchsuite.core.units import unit_ids

SRC = Path(__file__).resolve().parents[1] / "src" / "benchsuite"
APP = SRC.parents[1] / "native" / "app"

# Keys built at run time from a prefix (an id, an enum value): the prefix is enough to count
# their catalog entries as used. Each entry says where the dynamic key is built.
DYNAMIC_PREFIXES = (
    # core/i18n.py platform_text/platform_key (audio notes, pcstate advice): suffix per system
    "audio.dsp_rt.kind",
    "audio.dsp_rt.note.chains",
    "pcstate.startup.advice.where_to_disable",
    "pcstate.startup.finding.broken_items.recommendation",
    "pcstate.startup.info.state_rule",
    "pcstate.startup.info.microsoft_rule",
    "pcstate.processes.finding.heavy_app.advice_startup",
    "audio.driver_latency.metric.",
    "audio.dsp_rt.source.dpc",
    "audio.dsp_rt.fix_rt",
    "audio.dsp_rt.finding.rt",
    "audio.dsp_rt.finding.mmcss.",  # findings stored by runs before 0.2.5
    "bench.",  # Benchmark.title / .what (core/model.py)
    "domain.",  # DomainInfo.title / .summary (core/registry.py)
    "tool.",  # ToolSpec.title (core/model.py)
    "state.power_mode.",  # report/state.py mode_name
    "status.",
    "level.",
    "severity.",
    "unit.",  # enums and units (report, cli, units)
    "field.",  # info field / column labels (report/blocks.py label)
    "cli.help.",  # argparse help (cli.py _h)
    "cli.examples.",  # examples in each command's --help (cli.py _parser)
    "report.col.",
    "compare.col.",
    "compare.verdict.",
    "compare.from_zero.",  # report tables
    "pc.col.",  # PC table of the reports (report/pcs.py markdown)
    "fix.",  # resolution guides (report/guides.py)
    "system.setting.",  # names of Windows settings (domains/system/settings.py)
    "system.finding.",  # domains/system/health.py finding()
    # native/app/src/controller.rs and running.rs
    "app.level.",
    "app.pc.",
    "app.status.",
    "preflight.status.",
    "preflight.advice.",  # core/preflight.py level and advice kind
)

ITALIAN_ACCENTS = re.compile(r"[àèéìíòóùú]")
ITALIAN_WORDS = re.compile(
    r"\b(della|delle|degli|nella|nelle|sono|questo|questa|perché|anche|oppure|cartella|"
    r"eseguire|nessun[ao]?|disponibil[ei]|attenzione|scaricare|scaricati|misurare|"
    r"riavvio|avvio|spazio|programmi|dispositivo|velocità|prestazioni|consigliat[oa])\b",
    re.IGNORECASE,
)


def _flat_keys(lang: str) -> dict[str, str]:
    return catalog(lang)


def test_every_language_has_the_same_keys_and_placeholders() -> None:
    base = _flat_keys(i18n.FALLBACK)
    assert base, "the English catalog is empty"
    for lang in i18n.SUPPORTED:
        other = _flat_keys(lang)
        missing, extra = set(base) - set(other), set(other) - set(base)
        assert not missing, f"{lang}: missing keys {sorted(missing)[:20]}"
        assert not extra, f"{lang}: keys not in English {sorted(extra)[:20]}"
        wrong = [k for k in base if placeholders(base[k]) != placeholders(other[k])]
        assert not wrong, f"{lang}: placeholders differ for {wrong[:20]}"


def _constant_strings(node: ast.expr) -> list[str]:
    """String constants a key expression can evaluate to (literal or `a if cond else b`)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.IfExp):
        return _constant_strings(node.body) + _constant_strings(node.orelse)
    return []


def _literal_keys() -> dict[str, str]:
    """Every string literal passed as the first argument of T(...) or t(...) in src/, with its file."""
    found: dict[str, str] = {}
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in ("T", "t")  # t(): the escaped form (report/dashboard.py)
                and node.args
            ):
                for key in _constant_strings(node.args[0]):
                    found[key] = str(path.relative_to(SRC))
    return found


def _app_keys() -> dict[str, str]:
    """Every `"app.…"` literal of the desktop app (Rust and Slint), with its file. Rust's own unit
    tests, at the end of a file, are left out: one asks for a key that does not exist."""
    found: dict[str, str] = {}
    for path in [*(APP / "src").glob("*.rs"), *(APP / "ui").glob("*.slint")]:
        code = path.read_text(encoding="utf-8").split("#[cfg(test)]\nmod tests")[0]
        found.update({key: path.name for key in re.findall(r'"(app\.[a-z_.]*[a-z_])"', code)})
    return found


def test_keys_used_in_code_exist() -> None:
    base = _flat_keys(i18n.FALLBACK)
    used = _literal_keys() | _app_keys()
    missing = {k: f for k, f in used.items() if k not in base}
    assert not missing, f"keys used in code but not in the catalogs: {missing}"


def test_registered_items_have_their_texts() -> None:
    base = _flat_keys(i18n.FALLBACK)
    reg = registry.load()
    needed = [f"domain.{d.id}.{p}" for d in reg.domains for p in ("title", "summary")]
    needed += [f"bench.{b.id}.{p}" for b in reg.benchmarks for p in ("title", "what")]
    needed += [f"tool.{t}" for t in reg.tools]
    needed += [f"status.{s.value}" for s in Status] + [f"level.{lv.value}" for lv in Level]
    needed += [f"severity.{s.value}" for s in Severity] + [f"unit.{u}" for u in unit_ids()]
    # texts of the app chosen by a value of the engine
    needed += [f"app.level.{lv.value}" for lv in Level] + [f"app.status.{s.value}" for s in Status]
    needed += [f"app.pc.{s}" for s in ("ok", "warning", "critical")]
    missing = [k for k in needed if k not in base]
    assert not missing, f"missing catalog entries: {missing}"


def test_no_unused_keys() -> None:
    used = set(_literal_keys()) | set(_app_keys())
    unused = [
        k for k in _flat_keys(i18n.FALLBACK) if k not in used and not k.startswith(DYNAMIC_PREFIXES)
    ]
    assert not unused, f"catalog keys never used (remove them, or list a dynamic prefix): {unused}"


def _string_literals(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    return [
        (n.lineno, n.value)
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings
    ]


def test_no_italian_text_in_code() -> None:
    hits = []
    for path in SRC.rglob("*.py"):
        for line, text in _string_literals(path):
            if ITALIAN_ACCENTS.search(text) or ITALIAN_WORDS.search(text):
                hits.append(f"{path.relative_to(SRC)}:{line}: {text[:60]!r}")
    assert not hits, "Italian text in code (move it to the catalogs):\n" + "\n".join(hits[:40])


@pytest.mark.parametrize("lang", i18n.SUPPORTED)
def test_every_template_renders(lang: str) -> None:
    """Every entry formats with dummy values of the right kind for its placeholders."""
    for key, template in _flat_keys(lang).items():
        names = placeholders(template)
        for value in (1.5, "x"):
            try:
                template.format(**dict.fromkeys(names, value))
                break
            except (ValueError, TypeError):
                continue
        else:
            pytest.fail(f"{lang}: {key} cannot be formatted: {template!r}")


def test_render_and_fallbacks() -> None:
    assert render(T("common.yes"), "it") == "sì"
    assert render(T("common.yes"), "en") == "yes"
    assert render("data stays verbatim", "it") == "data stays verbatim"
    nested = T("runner.tool_problem", tool="x", problem=T("runner.admin_declined"))
    assert "amministratore" in render(nested, "it")
    with pytest.raises(i18n.CatalogError):
        render(T("no.such.key"), "en")


def test_language_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "config.json"
    monkeypatch.delenv("BENCH_LANG", raising=False)
    monkeypatch.setattr(i18n, "system_language", lambda: "it")
    assert i18n.resolve(None, config) == "it"  # nothing set: the system's
    i18n.save_language(config, "en")
    assert i18n.resolve(None, config) == "en"  # saved setting
    monkeypatch.setenv("BENCH_LANG", "it")
    assert i18n.resolve(None, config) == "it"  # environment beats the saved setting
    assert i18n.resolve("en", config) == "en"  # the flag beats everything
    i18n.save_language(config, "auto")
    monkeypatch.delenv("BENCH_LANG")
    assert i18n.resolve(None, config) == "it"
    with pytest.raises(i18n.CatalogError):
        i18n.resolve("fr", config)
    assert i18n.supported_or_fallback("it_IT.UTF-8") == "it"
    assert i18n.supported_or_fallback("de_DE") == "en"


def test_texts_survive_a_json_round_trip() -> None:
    text = T("runner.tool_problem", tool="7zip", problem=T("runner.admin_declined"))
    assert i18n.from_json(i18n.to_json(text)) == text
