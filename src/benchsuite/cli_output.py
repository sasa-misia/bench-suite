"""Where the command line talks to: the person at the terminal, or the app (`--events`), which
reads one JSON object per line and answers on the standard input (docs/app-protocol.md)."""

from __future__ import annotations

import ctypes
import json
import logging
import os
import queue
import signal
import sys
import threading
import time
from collections.abc import Iterable
from typing import Any, Protocol

import psutil

from benchsuite.core.i18n import T, UserText, render
from benchsuite.parameters.core import STOP_GRACE_S

log = logging.getLogger("bench.app")
STOP = "stop"
YES = "yes"


class Output(Protocol):
    def say(self, text: UserText) -> None: ...
    def confirm(self, question: UserText) -> bool: ...
    def event(self, kind: str, **data: Any) -> None: ...


class Terminal:
    """Text for a person. Events are for the app only: the same facts are said in words."""

    def say(self, text: UserText) -> None:
        print(render(text))

    def confirm(self, question: UserText) -> bool:
        answer = self._ask(render(question) + " " + render(T("cli.confirm.prompt")) + " ")
        if answer is None:
            self.say(question)
            self.say(T("cli.confirm.non_interactive"))
            return False
        return answer.lower() in render(T("cli.confirm.yes_words")).split(",")

    def event(self, kind: str, **data: Any) -> None:
        pass

    @staticmethod
    def _ask(prompt: str) -> str | None:
        """The answer typed in the terminal; None when nobody can type one. On Windows the null
        device says it is a terminal, so the end of the input counts as "nobody" too."""
        if not sys.stdin.isatty():
            return None
        try:
            return input(prompt).strip()
        except EOFError:
            return None


class JsonLines:
    """One JSON object per line. The app writes `yes` or `no` after an `ask`, and `stop` at any
    time; the end of the input is a stop too: without the app nobody sees the run any more."""

    def __init__(self, answers: Iterable[str]) -> None:
        self._answers: queue.Queue[bool] = queue.Queue()
        self._write = threading.Lock()
        _listen_to_interrupts()
        threading.Thread(target=self._listen, args=(answers,), daemon=True).start()

    def say(self, text: UserText) -> None:
        self.event("say", text=render(text))

    def confirm(self, question: UserText) -> bool:
        self.event("ask", text=render(question))
        return self._answers.get()

    def event(self, kind: str, **data: Any) -> None:
        with self._write:
            line = json.dumps({"event": kind, **data})
            try:
                print(line, flush=True)
            except OSError as exc:
                # The app is gone. Its end of the input stops the run, which must still save the
                # results and remove its files: that cannot depend on somebody reading this.
                log.warning("the app does not read any more (%s): %s", exc, line)

    def _listen(self, answers: Iterable[str]) -> None:
        for line in answers:
            word = line.strip()
            if word == STOP:
                break
            self._answers.put(word == YES)
        try:
            interrupt()
        finally:
            self._answers.put(False)  # a question that waits for an answer gets a no


def _listen_to_interrupts() -> None:
    """Windows hands down "ignore Ctrl+C" from a program to those it starts (seen when a shell
    starts the app in the background): the stop would do nothing. Back to the normal behaviour,
    for this process and for the ones it will start."""
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)


def interrupt() -> None:
    """What Ctrl+C does in a terminal: it reaches this process and the programs it started, so
    the run ends in the one way that is already handled (results saved, temporary files gone).
    A program that misses it (one that is just starting) would keep the run waiting for its
    end: after STOP_GRACE_S the ones still there are closed."""
    started = psutil.Process().children(recursive=True)
    if sys.platform == "win32":
        os.kill(0, signal.CTRL_C_EVENT)  # 0: every process of this console
    else:
        os.killpg(os.getpgrp(), signal.SIGINT)
    deadline = time.monotonic() + STOP_GRACE_S
    for process in started:
        try:
            _close(process, max(0.0, deadline - time.monotonic()))
        except psutil.NoSuchProcess:
            pass  # ended in the meantime: what was wanted
        except psutil.AccessDenied as exc:  # one that Windows runs as administrator
            log.warning("cannot close %s: %s", process.pid, exc)


def _close(process: psutil.Process, grace_s: float) -> None:
    try:
        process.wait(grace_s)
    except psutil.TimeoutExpired:
        process.terminate()
