"""Persistent snapshot of the managed tmux session.

Writes a small JSON file so roost can bring the tabs back after a reboot
or crash, where they were left: each tab in its folder with its last
command (`claude --resume <id>` for a Claude session) typed on the
prompt. Commands are never executed; the user presses Enter.

A tab stays in the snapshot until the user closes it. Telling "closed"
from "gone in a reboot" uses the tmux session's creation time: if the
session is the one the snapshot was taken of, a missing tab was closed;
if it is a newer one (or there is none), every tab is brought back.
"""

import json
import os
import shlex
import time
from dataclasses import dataclass, field
from typing import Sequence

from roost import claude_sessions
from roost.models import WindowInfo

SCHEMA_VERSION = 4
_READABLE_VERSIONS = (1, 2, 3, 4)
# How many startup copies of the snapshot to keep in snapshots/.
_BACKUPS_KEPT = 20


@dataclass
class SavedWindow:
    index: int
    name: str
    # Where the pane sat when the snapshot was taken.
    cwd: str = ""
    # The most recent command seen running in this window, which is not
    # necessarily one that was still running at snapshot time -- a window
    # idle at a prompt has no foreground process, but what it last ran is
    # exactly what the user wants back after a crash.
    last_command: str = ""
    # The directory `last_command` was launched from. The shell may have
    # cd'd since, so restoring into `cwd` can be the wrong place.
    last_command_cwd: str = ""
    # Live foreground process name at snapshot time ("bash" when idle).
    current_command: str = ""
    # tmux window id ("@12"), meaningful only within `session_created`.
    window_id: str = ""

    def restore_cwd(self) -> str:
        return self.last_command_cwd or self.cwd

    def identity(self) -> tuple[str, str]:
        """What makes two saved windows "the same thing to bring back"."""
        return (self.last_command, self.restore_cwd())


@dataclass
class Snapshot:
    saved_at: float = 0.0
    session: str = ""
    windows: list[SavedWindow] = field(default_factory=list)
    # When the tmux session was created (tmux's #{session_created}); 0 if
    # unknown, which old snapshots are.
    session_created: float = 0.0
    version: int = SCHEMA_VERSION


def state_dir() -> str:
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser(
        "~/.local/state"
    )
    return os.path.join(base, "roost")


def snapshot_path() -> str:
    return os.path.join(state_dir(), "last_session.json")


def backup_dir() -> str:
    return os.path.join(state_dir(), "snapshots")


def backup_current() -> str | None:
    """Copy the snapshot on disk aside before this run starts saving.

    One copy per roost start, newest _BACKUPS_KEPT kept. Cheap insurance
    for the case the parking logic does not cover.
    """
    src = snapshot_path()
    if not os.path.exists(src):
        return None
    os.makedirs(backup_dir(), exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst = os.path.join(backup_dir(), f"last_session-{stamp}.json")
    try:
        with open(src, "rb") as fin, open(dst, "wb") as fout:
            fout.write(fin.read())
    except OSError:
        return None
    old = sorted(
        f for f in os.listdir(backup_dir()) if f.startswith("last_session-")
    )
    for name in old[:-_BACKUPS_KEPT]:
        try:
            os.remove(os.path.join(backup_dir(), name))
        except OSError:
            pass
    return dst


def build_snapshot(
    session: str,
    windows: Sequence[WindowInfo],
    remembered: dict[str, tuple[str, str]] | None = None,
    resumes: dict[str, tuple[str, str]] | None = None,
) -> Snapshot:
    """Snapshot `windows`, preferring remembered commands over live ones.

    `remembered` maps window key -> (command, cwd it was launched from),
    carried across polls by the controller so a window idle at a prompt
    still records what it last ran.

    `resumes` maps window key -> (`claude ... --resume <id>`, cwd) and is
    updated in place: filled while a Claude runs in the window, and used
    once it has exited. Without it a Claude that quit (or was killed
    first during a shutdown) fell back to the plain command it was
    started with, and the restore opened a new, empty conversation.
    """
    remembered = remembered or {}
    if resumes is None:
        resumes = {}
    claudes = claude_sessions.live_sessions()
    saved = []
    for w in windows:
        # Only this machine's managed session is restored; other boxes
        # and sessions look after their own tabs.
        if w.dest is not None or (w.session or session) != session:
            continue
        # The controller keys its memory by WindowInfo.key. Looking it up
        # by w.id here never matched, so idle tabs lost their command.
        command, command_cwd = remembered.get(w.key, ("", ""))
        live = (
            claudes.get((w.session or session, w.id)) if w.dest is None else None
        )
        if live is not None:
            sid, claude_cwd, argv = live
            command = claude_sessions.resume_command(argv, sid)
            command_cwd = claude_cwd or command_cwd
            resumes[w.key] = (command, command_cwd)
        elif w.key in resumes and _is_claude(command or w.last_command):
            command, command_cwd = resumes[w.key]
        saved.append(
            SavedWindow(
                index=w.index,
                name=w.name,
                cwd=w.current_path,
                last_command=command or w.last_command,
                last_command_cwd=command_cwd,
                current_command=w.current_command,
                window_id=w.id,
            )
        )
    return Snapshot(saved_at=time.time(), session=session, windows=saved)


def _is_claude(command: str) -> bool:
    """True for a command line that starts Claude Code."""
    try:
        argv = shlex.split(command)
    except ValueError:
        argv = command.split()
    return bool(argv) and os.path.basename(argv[0]) == "claude"


def change_key(windows: Sequence[SavedWindow]) -> tuple:
    """Stable key for change-detection — excludes the timestamp."""
    return tuple(
        (
            w.index,
            w.name,
            w.cwd,
            w.last_command,
            w.last_command_cwd,
            w.current_command,
            w.window_id,
        )
        for w in windows
    )


def _window_dict(w: SavedWindow) -> dict:
    return {
        "index": w.index,
        "name": w.name,
        "cwd": w.cwd,
        "last_command": w.last_command,
        "last_command_cwd": w.last_command_cwd,
        "current_command": w.current_command,
        "window_id": w.window_id,
    }


def _window_from(raw: dict) -> SavedWindow:
    return SavedWindow(
        index=int(raw.get("index", 0) or 0),
        name=str(raw.get("name", "") or ""),
        cwd=str(raw.get("cwd", "") or ""),
        last_command=str(raw.get("last_command", "") or ""),
        last_command_cwd=str(raw.get("last_command_cwd", "") or ""),
        current_command=str(raw.get("current_command", "") or ""),
        window_id=str(raw.get("window_id", "") or ""),
    )


def save(snap: Snapshot) -> None:
    path = snapshot_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = {
        "version": snap.version,
        "saved_at": snap.saved_at,
        "session": snap.session,
        "session_created": snap.session_created,
        "windows": [_window_dict(w) for w in snap.windows],
    }
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, path)


def load() -> Snapshot | None:
    try:
        with open(snapshot_path()) as fh:
            data = json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    if not isinstance(data, dict) or data.get("version") not in _READABLE_VERSIONS:
        return None
    def windows_of(key: str) -> list[SavedWindow]:
        return [
            _window_from(raw)
            for raw in data.get(key, []) or []
            if isinstance(raw, dict)
        ]

    windows = windows_of("windows")
    # Version 3 kept not-yet-restored tabs in "parked": fold them in as
    # ordinary tabs (without a window id, so they count as missing).
    known = {(w.last_command, w.restore_cwd()) for w in windows if w.last_command}
    for w in windows_of("parked"):
        if w.last_command and (w.last_command, w.restore_cwd()) not in known:
            w.window_id = ""
            windows.append(w)
            known.add((w.last_command, w.restore_cwd()))
    return Snapshot(
        # The file's own version: restore treats pre-v4 files differently.
        version=int(data["version"]),
        saved_at=float(data.get("saved_at", 0.0) or 0.0),
        session=str(data.get("session", "") or ""),
        windows=windows,
        session_created=float(data.get("session_created", 0.0) or 0.0),
    )


def clear() -> None:
    try:
        os.remove(snapshot_path())
    except FileNotFoundError:
        pass
