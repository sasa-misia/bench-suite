# 0006 — Desktop app: a thin Rust + Slint window over the command line

- Status: Accepted
- Date: 2026-12-22
- Decided by: the maintainer, on the agent's proposal

## Context

The maintainer asked for a small, modern, light interface that offers every choice of the suite
and shows the progress, in C++, Rust or other, packed in one exe if feasible.

## Decision

- **Rust + Slint** with the software renderer: one exe, no runtime to install, no GPU used while
  the GPU is being measured.
- **The app drives the command line** ([protocol](../app-protocol.md)); the engine stays in Python.
  One implementation of every rule; the terminal keeps working alone.
- **The exe carries the project, not the tools.** Python and the libraries come at the first start,
  tools and models when a test needs them: they are several GB, and some have their own licences.
- **Toolchain in `.bench/`**, pinned by SHA-256, linking without Visual Studio.

## Consequences

A second language to maintain, limited to choices and drawing. Windows only for now (the source is
portable, the build script is not). Slint is used under its royalty-free licence, which asks for
the "Made with Slint" badge: it is in the page "Informazioni". The exe is not signed: SmartScreen
or an antivirus may warn.

Left to the terminal on purpose, being rare: `fetch` (download everything in advance), `clean
--downloads`, `config reference none`, `config lang auto`. `scan` is the choice of the modules
about the state of the PC.

## Alternatives considered

- C++ with Qt or WinUI: heavier to ship, or tied to Visual Studio.
- Tauri or Electron: a browser engine, which uses memory and CPU next to the tests.
- Python GUI in one exe (PyInstaller): slow start, often stopped by antiviruses.
