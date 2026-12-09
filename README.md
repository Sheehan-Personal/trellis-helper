# trellis-helper

## trellis-dock: views 1-3 follow the display set

TrellisWM keeps one layout per display set and pins each view to window numbers, so plugging in or
unplugging a monitor exposes the other layout's stale numbers. `trellis-dock` rebuilds views 1-3 of
whichever layout is live:

    1 = Zen | personal iTerm    2 = Archer Chrome | archer iTerm    3 = Golfbert Chrome | golfbert iTerm

    trellis-dock           rebuild the live layout if views 1-3 are wrong (backup, quit, write, relaunch)
    trellis-dock --check   print what would change; exit 0 if nothing, 1 if a change is needed
    trellis-dock watch     rebuild after the display set changes (started from ~/.zshrc, one at a time)

- **Which layout is live.** TrellisWM names its files `layout-<display UUID>|<Space UUID>.json`. The
  display is the main display's CoreGraphics UUID (`CGDisplayCreateUUIDFromDisplayID(CGMainDisplayID())`;
  `trellis-dock displays` prints it). The Space is the main display's current Space in
  `defaults export com.apple.spaces`. Laptop only = `37D8832A…`, Vienna monitor = `7152C211…`.
- **Windows are found live.** Zen by app, Chrome by profile hint, iTerm by the tmux session on its tty.
  When several match, the one already in that view wins, so a correct layout never changes.
- **Single-view panels.** TrellisWM drops a seat in a tabbed multi-view panel from its view's framing,
  so each window in views 1-3 gets its own panel. A window pushed out of rows 1-3 floats.
- **Framings come from the panels written**, never the old framings: after a relaunch TrellisWM can put a
  window back in its panel but leave it out of the framing.
- **Everything else is kept:** views 4+, other panels, floats and hidden windows.
- **Nothing changes when nothing is wrong:** no backup, quit or relaunch. Otherwise it copies the
  TrellisWM folder to `~/src/trellis-backups/<time>-pre-dock` before writing.
- **Auto-run.** Add to `~/.zshrc` (iTerm is a login item, so this starts at login):

      [[ $TERM_PROGRAM == iTerm.app ]] && { trellis-dock watch >>~/Library/Logs/trellis-dock.log 2>&1 &! }

  A lock lets only the first shell's watcher run. It polls the display set every 5 seconds and, once a
  change has held for 20 seconds, runs `trellis-dock`. It runs from iTerm because iTerm already has
  Accessibility; a launchd job would need its own grant.
- Install: `./install.sh` (links `~/.local/bin/trellis-dock` to this checkout). Tests:
  `python3 -m unittest discover -s tests`.

## Retired: the Swift helper (11/11)

TrellisWM 0.10.0 reattaches windows itself, and the helper's rewrites and relaunches fought it. The
notes below describe `main.swift` for reference.

Keeps TrellisWM saved views working when a window closes or the Mac restarts.

TrellisWM pins each view to window numbers and deletes a window from its layout file as soon
as it closes. This tool keeps its own snapshot of the layout, plus a stable name for every
window in it: the app, the Chrome profile (from the window title) or the tmux session (for
iTerm). Repair finds today's window for each name, writes the snapshot back with the new
numbers and relaunches TrellisWM.

    trellis-helper status     each view, and which windows are found (→ new number, ✗ not open)
    trellis-helper repair     reattach views; also restarts missing tmux sessions + iTerm windows
    trellis-helper snapshot   accept the current views as the ones to restore

- **How it runs:** iTerm is a login item, and `~/.zshrc` starts `trellis-helper login` from every plain
  iTerm shell. A lock lets only the first one run: it repairs (waiting up to 4 minutes for windows to
  open), then snapshots every 15 seconds. Before each snapshot it also reattaches views if an app
  restarted mid-session (an update, say) and its windows came back under new numbers. It runs from iTerm because iTerm already has Accessibility;
  as a launchd job it needs its own grant, and macOS wouldn't keep one for this ad-hoc-signed binary.
- **Snapshots** are only taken while no view has lost a window. If you remove a window from a view on
  purpose, run `trellis-helper snapshot` once.
- Snapshots: `~/Library/Application Support/trellis-helper/snapshots/` (last 20).
  Log: `~/Library/Logs/trellis-helper.log`. Install or rebuild: `./install.sh`.

## Plugging into an external display

TrellisWM keeps one layout file per display and desktop, named
`arrangement-<display id>|<desktop id>.json`. The helper snapshots and repairs every one of those
files, not only the display you're looking at, so the views you saved with the external display
attached are in the snapshots like any other.

- **Plugging in or unplugging** doesn't close any window, and a window keeps its number when it moves
  between screens, so there is nothing to repair. The views on each display's layout file stay as they were.
- **After a restart with the display attached,** `repair` matches each view's windows by name (app,
  Chrome profile, tmux session) and rewrites both displays' files, then relaunches TrellisWM.
- **A view you saved on the external display** is picked up by the next 15-second snapshot. Run
  `trellis-helper snapshot` to take it sooner.
- **The unplugged display's views don't block snapshots.** The health check ignores windows the snapshot
  couldn't name, so views on a display that isn't connected don't stop the laptop's views from being saved.
- **Positions and sizes are TrellisWM's.** The helper restores which windows belong to which view,
  not where they sit on the screen.
