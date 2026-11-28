# Changelog

## Unreleased — 2026-11-28

### Changed

- Tabs come back where they were left, without a restore dialog: after a
  reboot every saved tab is recreated in its folder with its last command
  (`claude … --resume <id>` for Claude sessions) typed on the prompt, not
  run. An existing tab with the same name, or the only idle shell in the
  same folder, is reused instead of opening a duplicate.
- A restored command that was never run stays with its tab across any
  number of restarts. Only closing the tab drops it. "Closed" is told
  apart from "gone in a reboot" by the tmux session's creation time,
  which the snapshot now records (format v4; v1–v3 still load).

### Added

- Claude session history window (header button): every known session,
  from roost's own history plus Claude Code's transcripts, with a filter.
  "Show tab" jumps to a session that already has a tab; "Open" starts one
  in a new tab; a session running outside roost's tabs is not started twice.
- A copy of the snapshot is kept at every start in
  `~/.local/state/roost/snapshots/` (newest 20).

### Fixed

- Idle tabs lost their last command in the snapshot (memory looked up by
  window id instead of the window key), so restores came up as bare shells.
- A new tab (+) no longer makes the tabs jump a poll later, and keeps the
  focus: a single-box refresh kept the wrong box order, and a poll that
  started before the tab existed could drop it and clear the selection.

## v0.1.0 — 2026-04-14

First public release. The project was previously developed under the
working name **conbrowse** and renamed to **roost** for v0.1.

### Features

- Single GTK 3 window onto a managed `tmux` session.
- Overview page with one card per tmux window, showing name, index,
  and a tiny live preview of the contents.
- Per-window tab strip; click to switch, `Ctrl+Shift+T/W/R/O` and
  `F5` for new / close / rename / overview / refresh.
- One persistent `Vte.Terminal` running `tmux attach`. Tab switches
  call `tmux select-window`; the attached client follows.
- Right-click context menu in the terminal: Copy / Paste / Select All.
  `Ctrl+Shift+C/V` and `Ctrl+Insert` / `Shift+Insert` also work.
- Preferences dialog: overview font size (2–14 pt) and theme picker
  (Ubuntu Brown / Black / White / Soft White). Settings persist to
  `~/.config/roost/settings.json`.
- First-run installer: `run.sh` writes a `.desktop` entry and a
  themed icon to `~/.local/share/`, so the app can be pinned to the
  GNOME dash.
- Polling sync against external `tmux` changes (default 1.5 s).

### Migrating from `conbrowse`

If you used the project under its old name:

- The tmux session was renamed from `console-browser` to `roost`.
  To preserve your existing windows, run once from any shell:
  ```
  tmux rename-session -t console-browser roost
  ```
- The settings file moved from `~/.config/conbrowse/settings.json` to
  `~/.config/roost/settings.json`. Either copy it across or
  re-configure from the Preferences dialog.
- The desktop file moved from `org.conbrowse.Conbrowse.desktop` to
  `org.roost.Roost.desktop`. The first launch of the renamed app
  installs the new file; the old one can be deleted by hand.
