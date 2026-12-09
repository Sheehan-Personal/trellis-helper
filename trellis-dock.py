#!/usr/bin/env python3
"""Rebuild TrellisWM views 1-3 for whichever display set is live.

Views: 1 = Zen | personal iTerm, 2 = Archer Chrome | archer iTerm,
3 = Golfbert Chrome | golfbert iTerm, each window in its own single-view panel
(TrellisWM drops a seat in a tabbed multi-view panel from the view's framing).
Windows are found live: Chrome by profile hint, iTerm by the tmux session on its tty.
Everything else in the live world (views 4+, other panels, floats, hidden) is kept.

    trellis-dock           rebuild the live world if views 1-3 are wrong (backup, quit, write, relaunch)
    trellis-dock --check   print what would change; exit 0 if nothing, 1 if a change is needed
    trellis-dock watch     poll the display set; after a change settles, rebuild (one watcher, lock)
"""
import copy, fcntl, json, os, plistlib, shutil, subprocess, sys, time

APP = os.path.expanduser("~/Library/Application Support/TrellisWM")
STATE = os.path.expanduser("~/Library/Application Support/trellis-dock")
BACKUPS = os.path.expanduser("~/src/trellis-backups")
HINT = {"archer": "h786a17e4eeea64b2", "golfbert": "hfcb1c6b3a27e54ab"}
ZEN, CHROME, ITERM = "app.zen-browser.zen", "com.google.Chrome", "com.googlecode.iterm2"
VIEWS = (("zen", "personal"), ("archerC", "archer"), ("golfC", "golfbert"))  # views 1, 2, 3
POLL, SETTLE = 5, 20  # seconds


# ---------------------------------------------------------------- pure: which window plays each role

def is_live(seat, alive):
    return not seat.get("imported") and bool(seat.get("pid")) and alive(seat["pid"])


def tree_ids(node):
    """Every panel view id under a tree node, in order."""
    if node.get("kind") == "panel":
        return list(node["views"])
    return [i for c in node.get("children", []) for i in tree_ids(c)]


def pick_roles(lay, sessions, alive):
    """{role: seat id} for live windows, plus the roles with no live window.

    sessions maps a tmux session name to its iTerm window numbers. Among several
    candidates, keep the one already in that view's framing, then in that view's row,
    then anywhere in the tree, then the lowest window number, so a correct layout
    never churns."""
    seats, root = lay["seats"], lay["doc"]["root"]
    rows = root.get("children", []) if root.get("kind") == "split" else []
    by_num = {s["number"]: sid for sid, s in seats.items()}
    in_tree = set(tree_ids(root))

    def match(role):
        if role == "zen":
            return [sid for sid, s in seats.items() if s.get("bundleID") == ZEN]
        if role in ("archerC", "golfC"):
            hint = HINT["archer" if role == "archerC" else "golfbert"]
            return [sid for sid, s in seats.items() if s.get("bundleID") == CHROME and s.get("hint") == hint]
        return [by_num[n] for n in sessions.get(role, []) if n in by_num and seats[by_num[n]].get("bundleID") == ITERM]

    roles, missing = {}, []
    for n, pair in enumerate(VIEWS):
        framing = set(lay["framings"].get(str(n + 1), []))
        row = set(tree_ids(rows[n])) if n < len(rows) else set()
        for role in pair:
            cands = [sid for sid in match(role) if is_live(seats[sid], alive)]
            cands.sort(key=lambda sid: (sid not in framing, sid not in row, sid not in in_tree, seats[sid]["number"]))
            if cands:
                roles[role] = cands[0]
            else:
                missing.append(role)
    return roles, missing


# ---------------------------------------------------------------- pure: rewrite one doc

def _row(n, a, b, old=None):
    """An x split of two single-view panels, keeping the old row's id, weights and panel flags."""
    olds = old["children"] if old else [{}, {}]
    kids = [dict({k: v for k, v in o.items() if k not in ("id", "selected", "views")},
                 id=i, kind="panel", selected=i, views=[i]) for o, i in zip(olds, (a, b))]
    if old:
        return dict(old, children=kids)
    return {"axis": "x", "children": kids, "id": f"split-v{n}", "kind": "split", "weights": [0.7, 0.3]}


def _is_row(node):
    return (node is not None and node.get("kind") == "split" and node.get("axis") == "x"
            and len(node["children"]) == 2 and all(c.get("kind") == "panel" for c in node["children"]))


def _strip_panel(panel, drop):
    """Remove ids from a panel in place; False if it is now empty."""
    panel["views"] = [v for v in panel["views"] if v not in drop]
    if not panel["views"]:
        return False
    if panel["selected"] not in panel["views"]:
        panel["selected"] = panel["views"][0]
    if panel["id"] in drop:
        panel["id"] = panel["views"][0]
    return True


def _strip_tree(node, drop):
    """Remove ids from a subtree in place; False if the node is now empty."""
    if node.get("kind") == "panel":
        return _strip_panel(node, drop)
    if node.get("kind") != "split":
        return True
    keep = [(c, w) for c, w in zip(node["children"], node["weights"]) if _strip_tree(c, drop)]
    node["children"], node["weights"] = [c for c, _ in keep], [w for _, w in keep]
    return bool(keep)


def _float(i):
    return {"panel": {"id": i, "selected": i, "tabbed": False, "views": [i]},
            "rect": {"h": 0.7, "w": 0.4, "x": 0.1, "y": 0.05}, "size": {"h": 0.7, "w": 0.4}, "z": 50}


def plan_doc(doc, views):
    """Views 1-3 become the first three rows of the root, as single-view panels.

    Returns (new doc, ids that were floated). The targets are removed from every
    other panel, float and hidden entry; anything pushed out of rows 1-3 that is
    nowhere else floats instead of vanishing. Later rows, floats and hidden stay."""
    doc = copy.deepcopy(doc)
    targets = {i for v in views for i in v}
    root = doc["root"]
    if not (root.get("kind") == "split" and root.get("axis") == "y"):
        root = doc["root"] = {"axis": "y", "children": [root], "id": "split-root", "kind": "split", "weights": [1.0]}
    kids, weights = root["children"], root["weights"]
    pushed = []
    for n, (a, b) in enumerate(views):
        old = kids[n] if n < len(kids) else None
        if _is_row(old):
            pushed += tree_ids(old)
            kids[n] = _row(n + 1, a, b, old)
        else:
            kids.insert(n, _row(n + 1, a, b))
            weights.insert(n, 1 / len(kids))
            total = sum(weights)
            weights[:] = [w / total for w in weights]

    rest = kids[len(views):]
    keep = [(c, w) for c, w in zip(rest, weights[len(views):]) if _strip_tree(c, targets)]
    kids[len(views):] = [c for c, _ in keep]
    weights[len(views):] = [w for _, w in keep]
    doc["floating"] = [f for f in doc.get("floating", []) if _strip_panel(f["panel"], targets)]
    doc["hidden"] = [h for h in doc.get("hidden", []) if _strip_panel(h["panel"], targets)]

    present = set(tree_ids(root)) | {v for f in doc["floating"] for v in f["panel"]["views"]} \
        | {v for h in doc["hidden"] for v in h["panel"]["views"]}
    floated = [i for i in dict.fromkeys(pushed) if i not in present]
    doc["floating"] += [_float(i) for i in floated]
    return doc, floated


def plan(lay, arr, roles):
    """New (layout, arrangement) with views 1-3 set from roles. Framings always come
    from the panels written here, never from the old framings."""
    seats = lay["seats"]
    w = lambda sid: f"w{seats[sid]['number']}"
    sviews = [(roles[a], roles[b]) for a, b in VIEWS]
    wviews = [(w(a), w(b)) for a, b in sviews]

    lay, arr = copy.deepcopy(lay), copy.deepcopy(arr)
    lay["doc"], floated = plan_doc(lay["doc"], sviews)
    arr["doc"], _ = plan_doc(arr["doc"], wviews)
    for n in range(len(VIEWS)):
        lay["framings"][str(n + 1)] = list(sviews[n])
        arr["framings"][str(n + 1)] = list(wviews[n])
    for sid in floated:
        if sid in lay["seats"]:
            lay["seats"][sid]["placement"] = "floating"
    for v in sviews:
        for sid in v:
            lay["seats"][sid]["placement"] = "docked"
            arr.setdefault("owners", {})[w(sid)] = seats[sid]["bundleID"]
    return lay, arr


def describe(old_arr, new_arr):
    """Human lines for what plan() changed, in window numbers."""
    lines = []
    for n in range(1, len(VIEWS) + 1):
        a, b = old_arr["framings"].get(str(n)), new_arr["framings"][str(n)]
        if a != b:
            lines.append(f"view {n} framing: {a} -> {b}")
        rows = lambda d: d["doc"]["root"].get("children", [])
        oldrow = rows(old_arr)[n - 1] if len(rows(old_arr)) >= n else None
        newrow = rows(new_arr)[n - 1]
        shape = lambda r: [c.get("views") for c in r.get("children", [])] if r else None
        if shape(oldrow) != shape(newrow):
            lines.append(f"view {n} panels: {shape(oldrow)} -> {shape(newrow)}")
    floats = lambda d: [f["panel"]["views"] for f in d["doc"].get("floating", [])]
    if floats(old_arr) != floats(new_arr):
        lines.append(f"floats: {floats(old_arr)} -> {floats(new_arr)}")
    if old_arr["doc"] != new_arr["doc"] and not lines:
        lines.append("tree: other panels lose views 1-3 windows")
    if old_arr.get("owners") != new_arr.get("owners"):
        lines.append("owners updated")
    return lines


# ---------------------------------------------------------------- live macOS state

def _cg():
    import ctypes
    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cs = ctypes.CDLL("/System/Library/Frameworks/ColorSync.framework/ColorSync")
    cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cg.CGMainDisplayID.restype = ctypes.c_uint32
    cg.CGGetActiveDisplayList.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)]
    cs.CGDisplayCreateUUIDFromDisplayID.restype = ctypes.c_void_p
    cs.CGDisplayCreateUUIDFromDisplayID.argtypes = [ctypes.c_uint32]
    cf.CFUUIDCreateString.restype = ctypes.c_void_p
    cf.CFUUIDCreateString.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
    cf.CFRelease.argtypes = [ctypes.c_void_p]

    def uuid(did):
        u = cs.CGDisplayCreateUUIDFromDisplayID(did)
        s = cf.CFUUIDCreateString(None, u)
        buf = ctypes.create_string_buffer(64)
        cf.CFStringGetCString(s, buf, 64, 0x08000100)  # kCFStringEncodingUTF8
        cf.CFRelease(s); cf.CFRelease(u)
        return buf.value.decode()

    count = ctypes.c_uint32()
    cg.CGGetActiveDisplayList(0, None, ctypes.byref(count))
    ids = (ctypes.c_uint32 * count.value)()
    cg.CGGetActiveDisplayList(count.value, ids, ctypes.byref(count))
    return uuid(cg.CGMainDisplayID()), sorted(uuid(d) for d in ids)


def main_size():
    """Width and height of the main display in points; its origin is 0, 0 in window coordinates."""
    import ctypes

    class Rect(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("w", ctypes.c_double), ("h", ctypes.c_double)]

    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cg.CGMainDisplayID.restype = ctypes.c_uint32
    cg.CGDisplayBounds.restype = Rect
    cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
    r = cg.CGDisplayBounds(cg.CGMainDisplayID())
    return int(r.w), int(r.h)


def displays():
    """(main display UUID, sorted active display UUIDs). TrellisWM names its files by these UUIDs."""
    return _cg()


def current_space(main_uuid):
    """The current Space UUID on the main display, from the Dock's com.apple.spaces prefs."""
    raw = subprocess.run(["defaults", "export", "com.apple.spaces", "-"], capture_output=True).stdout
    mons = plistlib.loads(raw)["SpacesDisplayConfiguration"]["Management Data"]["Monitors"]
    for m in mons:  # "Main" when Spaces span displays; the display UUID when each display has its own
        if m.get("Display Identifier") in ("Main", main_uuid) and m.get("Current Space"):
            return m["Current Space"]["uuid"]
    sys.exit("no current Space found in com.apple.spaces")


def live_world():
    main, _ = displays()
    return f"{main}|{current_space(main)}"


def osa(script):
    return subprocess.run(["osascript", "-e", script], capture_output=True, text=True).stdout.strip()


def iterm_by_session():
    """{tmux session: [iTerm window numbers]} via each window's tty."""
    clients = subprocess.run(["tmux", "list-clients", "-F", "#{client_tty} #{session_name}"],
                             capture_output=True, text=True).stdout.splitlines()
    tty2sess = dict(l.split(" ", 1) for l in clients if " " in l)
    out = osa('set o to ""\ntell application "iTerm2" to repeat with w in windows\n'
              'set o to o & (id of w) & " " & (tty of current session of current tab of w) & linefeed\nend repeat\nreturn o')
    res = {}
    for line in out.splitlines():
        if " " in line:
            wid, tty = line.split(" ", 1)
            res.setdefault(tty2sess.get(tty, "?"), []).append(int(wid))
    return res


def pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def stranded(move):
    """Zen/Chrome/iTerm windows outside the main display's bounds; moved onto it if move.
    TrellisWM only seats windows on its display, so a missing role may be one of these."""
    W, H = main_size()
    found = []
    for proc in ("Zen", "Google Chrome", "iTerm2"):
        n = osa(f'tell application "System Events" to tell process "{proc}" to count windows') or "0"
        for i in range(1, int(n) + 1):
            pos = osa(f'tell application "System Events" to tell process "{proc}" to get position of window {i}')
            if not pos:
                continue
            x, y = (int(v) for v in pos.split(", "))
            if not (0 <= x < W and 0 <= y < H):
                found.append(f"{proc}#{i}")
                if move:
                    osa(f'tell application "System Events" to tell process "{proc}" to set position of window {i} to {{200, 100}}')
    return found


# ---------------------------------------------------------------- commands

def paths(world):
    return f"{APP}/layout-{world}.json", f"{APP}/arrangement-{world}.json"


def load(world):
    lp, ap = paths(world)
    with open(lp) as f, open(ap) as g:
        return json.load(f), json.load(g)


def compute(world, sessions):
    lay, arr = load(world)
    roles, missing = pick_roles(lay, sessions, pid_alive)
    if missing:
        return lay, arr, roles, missing, None, None
    new_lay, new_arr = plan(lay, arr, roles)
    return lay, arr, roles, missing, new_lay, new_arr


def dock(check):
    world = live_world()
    lp, _ = paths(world)
    print("live world:", world)
    if not os.path.exists(lp):
        sys.exit(f"TrellisWM has no layout for this display set yet ({lp}); arrange it once by hand")
    sessions = iterm_by_session()
    lay, arr, roles, missing, new_lay, new_arr = compute(world, sessions)
    if missing:
        away = stranded(move=not check)
        print(f"no live window for {missing}; off-screen: {away or 'none'}")
        if check or not away:
            return 1
        time.sleep(4)  # let TrellisWM adopt the moved windows
        lay, arr, roles, missing, new_lay, new_arr = compute(world, sessions)
        if missing:
            sys.exit(f"still no live window for {missing}; open it and rerun")
    w = lambda sid: f"w{lay['seats'][sid]['number']}"
    print("roles:", {r: w(s) for r, s in roles.items()})
    if (new_lay, new_arr) == (lay, arr):
        print("no change: views 1-3 already point at the live windows")
        return 0
    for line in describe(arr, new_arr):
        print("  " + line)
    if check:
        return 1

    bak = f"{BACKUPS}/{time.strftime('%Y%m%d-%H%M%S')}-pre-dock"
    shutil.copytree(APP, bak)
    print("backup:", bak)
    osa('tell application "TrellisWM" to quit')
    for _ in range(40):
        if subprocess.run(["pgrep", "-x", "TrellisWM"], capture_output=True).returncode:
            break
        time.sleep(0.5)
    lay, arr, roles, missing, new_lay, new_arr = compute(world, sessions)  # TrellisWM saves on quit
    if missing:
        subprocess.run(["open", "-a", "TrellisWM"])
        sys.exit(f"after quit, no live window for {missing}; relaunched unchanged")
    for path, obj in zip(paths(world), (new_lay, new_arr)):
        with open(path, "w") as f:
            f.write(json.dumps(obj, sort_keys=True, separators=(",", ":")))
    subprocess.run(["open", "-a", "TrellisWM"])
    print("views:", {k: v for k, v in new_arr["framings"].items() if k in ("1", "2", "3")})
    return 0


def display_set():
    """Active display UUIDs, read in a fresh process so a long-lived watcher never sees a stale list."""
    out = subprocess.run([sys.executable, "-I", os.path.realpath(__file__), "displays"],
                         capture_output=True, text=True).stdout.strip()
    return out or None


def watch():
    os.makedirs(STATE, exist_ok=True)
    lock = open(f"{STATE}/watch.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0  # another shell's watcher has it
    log = lambda *a: print(time.strftime("%F %T"), *a, flush=True)
    last = display_set()
    log("watching displays:", last)
    while True:
        time.sleep(POLL)
        cur = display_set()
        if cur is None or cur == last:
            continue
        stable = time.time()
        while time.time() - stable < SETTLE:  # wait until the set holds still for SETTLE seconds
            time.sleep(POLL)
            now = display_set()
            if now != cur:
                cur, stable = now, time.time()
        log("display set changed:", last, "->", cur)
        last = cur
        try:
            dock(check=False)
        except SystemExit as e:
            log("trellis-dock:", e)
        except Exception as e:  # keep watching; the next change gets another try
            log("trellis-dock failed:", repr(e))
        sys.stdout.flush()


def main(argv):
    if argv[1:] == ["displays"]:
        main_uuid, active = displays()
        print(main_uuid, ",".join(active))
        return 0
    if argv[1:] == ["watch"]:
        return watch()
    if argv[1:] in ([], ["--check"]):
        return dock(check=bool(argv[1:]))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
