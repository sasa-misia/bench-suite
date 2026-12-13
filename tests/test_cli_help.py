"""The quick guide and the terminal help cover every command, module and benchmark."""

from __future__ import annotations

import pytest

from benchsuite import cli, cli_help
from benchsuite.core import i18n, registry


@pytest.fixture(params=i18n.SUPPORTED)
def lang(request: pytest.FixtureRequest) -> str:
    return str(request.param)


def test_no_command_shows_the_guide(capsys: pytest.CaptureFixture[str], lang: str) -> None:
    assert cli.main(["--lang", lang]) == 0
    out = capsys.readouterr().out
    for name in (*cli_help.COMMAND_TEXT, *(d.id for d in registry.load().domains)):
        assert f"  {name} " in out
    assert "run --level quick" in out


def test_every_command_is_in_the_guide() -> None:
    assert set(cli_help._commands(cli._parser())) == set(cli_help.COMMAND_TEXT)


def test_help_of_every_module_and_benchmark(capsys: pytest.CaptureFixture[str], lang: str) -> None:
    reg = registry.load()
    for bench in reg.benchmarks:
        assert cli.main(["help", bench.id, "--lang", lang]) == 0
        assert f"run --only {bench.id}" in capsys.readouterr().out
    for domain in reg.domains:
        assert cli.main(["help", domain.id, "--lang", lang]) == 0
        out = capsys.readouterr().out
        assert all(b.id in out for b in reg.benchmarks if b.domain == domain.id)


def test_help_flag_works_everywhere(capsys: pytest.CaptureFixture[str], lang: str) -> None:
    for argv in (["--help"], ["-h"], *([name, "--help"] for name in cli_help.COMMAND_TEXT)):
        with pytest.raises(SystemExit) as end:
            cli.main(["--lang", lang, *argv])
        assert end.value.code == 0
        assert cli_help.launcher() in capsys.readouterr().out  # the examples
    assert cli.main(["audio", "--help", "--lang", lang]) == 0
    assert "audio.dsp_rt" in capsys.readouterr().out


def test_help_of_a_command_and_of_a_typo(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["help", "run", "--lang", "en"]) == 0
    assert "--temp-dir" in capsys.readouterr().out
    assert cli.main(["help", "audoi", "--lang", "en"]) == 2
    assert "audio" in capsys.readouterr().out
