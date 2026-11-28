"""A window listing every known Claude session, to reopen or jump to.

Sources, merged by session id: roost's own history (sessions it saw
running, with their names and exact command lines) and the transcripts
Claude Code keeps under ~/.claude/projects (which reach back further).

Per session one action: "Show tab" when it already has a tab -- running
there, or its resume command waiting on the prompt -- otherwise "Open",
which starts it in a new tab. A session running outside the tabs roost
shows gets no button, so it is never started twice.
"""

import time
from typing import Callable

import gi

gi.require_version("Gtk", "3.0")

from gi.repository import GLib, Gtk, Pango  # noqa: E402

from roost import claude_sessions  # noqa: E402
from roost.claude_sessions import SessionRecord  # noqa: E402

REFRESH_MS = 3000


class HistoryWindow(Gtk.Window):
    def __init__(
        self,
        parent: Gtk.Window,
        controller,
        on_jump: Callable[[str], None],
    ) -> None:
        super().__init__(title="Claude session history")
        self.set_transient_for(parent)
        self.set_default_size(820, 560)
        self._controller = controller
        self._on_jump = on_jump
        self._key: tuple = ()

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        outer.set_margin_top(10)
        outer.set_margin_bottom(10)
        outer.set_margin_start(10)
        outer.set_margin_end(10)
        self.add(outer)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._search = Gtk.SearchEntry()
        self._search.set_placeholder_text("Filter by name, folder or id")
        self._search.set_hexpand(True)
        self._search.connect("search-changed", lambda *_: self.refresh(True))
        bar.pack_start(self._search, True, True, 0)
        self._count = Gtk.Label(xalign=1.0)
        bar.pack_end(self._count, False, False, 0)
        outer.pack_start(bar, False, False, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)
        self._list = Gtk.ListBox()
        self._list.set_selection_mode(Gtk.SelectionMode.NONE)
        scrolled.add(self._list)
        outer.pack_start(scrolled, True, True, 0)

        self._timer = GLib.timeout_add(REFRESH_MS, self._tick)
        self.connect("destroy", self._on_destroy)
        self.refresh(True)
        self.show_all()

    # -- data ---------------------------------------------------------------

    def _records(self) -> list[SessionRecord]:
        history = self._controller.claude_history
        merged: dict[str, SessionRecord] = {
            r.session_id: r for r in claude_sessions.transcripts()
        }
        for rec in history.records.values():
            seen = merged.get(rec.session_id)
            if seen is not None and not rec.cwd:
                rec.cwd = seen.cwd
            # roost's record wins: real name and the exact command line.
            if seen is not None and seen.last_seen > rec.last_seen:
                rec = SessionRecord(**{**rec.__dict__, "last_seen": seen.last_seen})
            merged[rec.session_id] = rec
        live = history.live
        return sorted(
            merged.values(),
            key=lambda r: (r.session_id not in live, -r.last_seen),
        )

    # -- view ---------------------------------------------------------------

    def _tick(self) -> bool:
        self.refresh()
        return True

    def refresh(self, force: bool = False) -> None:
        self._controller.refresh_claudes()
        live = self._controller.claude_history.live
        query = self._search.get_text().strip().lower()
        rows = []
        for rec in self._records():
            hay = f"{rec.name} {rec.cwd} {rec.session_id}".lower()
            if query and query not in hay:
                continue
            tab = self._controller.tab_for_claude(rec.session_id)
            rows.append((rec, rec.session_id in live, tab))
        key = tuple(
            (r.session_id, r.name, r.cwd, int(r.last_seen), running, tab)
            for r, running, tab in rows
        )
        if key == self._key and not force:
            return
        self._key = key
        for child in self._list.get_children():
            self._list.remove(child)
        for rec, running, tab in rows:
            self._list.add(self._row(rec, running, tab))
        n_live = sum(1 for _r, running, _t in rows if running)
        self._count.set_text(f"{len(rows)} sessions · {n_live} running")
        self._list.show_all()

    def _row(self, rec: SessionRecord, running: bool, tab: str | None):
        row = Gtk.ListBoxRow()
        hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        hb.set_margin_top(5)
        hb.set_margin_bottom(5)
        hb.set_margin_start(6)
        hb.set_margin_end(6)

        text = Gtk.Label(xalign=0.0)
        text.set_hexpand(True)
        text.set_line_wrap(True)
        text.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        if running:
            state = "running"
        elif tab is not None:
            state = "in a tab, waiting for Enter"
        else:
            state = f"last active {_when(rec.last_seen)}"
        esc = GLib.markup_escape_text
        text.set_markup(
            f"<b>{esc(rec.name or rec.session_id[:8])}</b>  "
            f"<small>{esc(state)}</small>\n"
            f"<small>{esc(rec.cwd or '?')} · {esc(rec.session_id)}</small>"
        )
        text.set_tooltip_text(rec.command)
        hb.pack_start(text, True, True, 0)

        if tab is not None:
            btn = Gtk.Button(label="Show tab")
            btn.connect("clicked", lambda *_: self._on_jump(tab))
            hb.pack_end(btn, False, False, 0)
        elif running:
            note = Gtk.Label(label="running outside roost's tabs")
            note.set_sensitive(False)
            hb.pack_end(note, False, False, 0)
        else:
            btn = Gtk.Button(label="Open")
            btn.set_tooltip_text(
                f"New tab in {rec.cwd or '~'}, running:\n{rec.command}"
            )
            btn.connect("clicked", lambda *_: self._open(rec))
            hb.pack_end(btn, False, False, 0)
        row.add(hb)
        return row

    def _open(self, rec: SessionRecord) -> None:
        key = self._controller.open_claude(rec)
        if key is not None:
            self._on_jump(key)
        self.refresh(True)

    def _on_destroy(self, *_args) -> None:
        if self._timer is not None:
            GLib.source_remove(self._timer)
            self._timer = None


def _when(ts: float) -> str:
    if not ts:
        return "?"
    secs = max(0.0, time.time() - ts)
    if secs < 3600:
        return f"{int(secs // 60)}m ago"
    if secs < 86400:
        return f"{int(secs // 3600)}h ago"
    days = int(secs // 86400)
    return f"{days}d ago" if days < 14 else time.strftime("%Y-%m-%d", time.localtime(ts))
