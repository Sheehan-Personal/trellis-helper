"""Pure-function tests for trellis-dock on fixtures copied from real TrellisWM files.

laptop-tabbed-panel: 12/9 broken state (personal iTerm w960 tabbed with Chrome w923 in view 1).
laptop-fixed:        the same world after the hand fix (views 1-3 single-view panels).
monitor:             the Vienna monitor world, with floats.
"""
import copy, importlib.util, json, os, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("trellis_dock", os.path.join(HERE, "..", "trellis-dock.py"))
td = importlib.util.module_from_spec(spec)
spec.loader.exec_module(td)


def fixture(name):
    with open(os.path.join(HERE, "fixtures", f"{name}.json")) as f:
        d = json.load(f)
    return d["layout"], d["arrangement"]


def sid(lay, number):
    return next(s for s, seat in lay["seats"].items() if seat["number"] == number)


def roles_by_number(lay, **nums):
    return {role: sid(lay, n) for role, n in nums.items()}


LIVE = dict(zen=121, personal=960, archerC=923, archer=4454, golfC=914, golfbert=4427)
SESSIONS = {"personal": [960], "archer": [4454], "golfbert": [4427]}
alive = lambda pid: True


def to_w(lay, x):
    """Layout ids -> arrangement ids, to check both files describe the same tree."""
    m = {s: f"w{seat['number']}" for s, seat in lay["seats"].items()}
    if isinstance(x, dict):
        return {k: to_w(lay, v) for k, v in x.items()}
    if isinstance(x, list):
        return [to_w(lay, v) for v in x]
    return m.get(x, x) if isinstance(x, str) else x


def rows(arr):
    return [[c["views"] for c in r["children"]] for r in arr["doc"]["root"]["children"][:3]]


class FixedLayoutIsNoOp(unittest.TestCase):
    def test_laptop_fixed_needs_no_change(self):
        lay, arr = fixture("laptop-fixed")
        new_lay, new_arr = td.plan(lay, arr, roles_by_number(lay, **LIVE))
        self.assertEqual(new_arr, arr)
        self.assertEqual(new_lay, lay)

    def test_monitor_needs_no_change_and_keeps_floats(self):
        lay, arr = fixture("monitor")
        new_lay, new_arr = td.plan(lay, arr, roles_by_number(lay, **LIVE))
        self.assertEqual(new_arr, arr)
        self.assertEqual(new_lay, lay)


class TabbedPanelIsSplitOut(unittest.TestCase):
    def setUp(self):
        self.lay, self.arr = fixture("laptop-tabbed-panel")
        self.new_lay, self.new_arr = td.plan(self.lay, self.arr, roles_by_number(self.lay, **LIVE))

    def test_views_1_to_3_are_single_view_panels(self):
        self.assertEqual(rows(self.new_arr), [[["w121"], ["w960"]], [["w923"], ["w4454"]], [["w914"], ["w4427"]]])

    def test_framings_come_from_panels(self):
        f = self.new_arr["framings"]
        self.assertEqual([f["1"], f["2"], f["3"]], [["w121", "w960"], ["w923", "w4454"], ["w914", "w4427"]])

    def test_other_views_are_kept(self):
        for k in ("4", "5", "6"):
            self.assertEqual(self.new_arr["framings"][k], self.arr["framings"][k])
            self.assertEqual(self.new_lay["framings"][k], self.lay["framings"][k])
        self.assertEqual(self.new_arr["doc"]["root"]["children"][3:], self.arr["doc"]["root"]["children"][3:])
        self.assertEqual(self.new_arr["doc"]["hidden"], self.arr["doc"]["hidden"])

    def test_displaced_window_floats(self):
        floats = [f["panel"]["views"] for f in self.new_arr["doc"]["floating"]]
        self.assertEqual(floats, [["w11913"]])
        self.assertEqual(self.new_lay["seats"][sid(self.lay, 11913)]["placement"], "floating")

    def test_layout_and_arrangement_agree(self):
        self.assertEqual(to_w(self.new_lay, self.new_lay["doc"]), self.new_arr["doc"])
        self.assertEqual(to_w(self.new_lay, self.new_lay["framings"]), self.new_arr["framings"])

    def test_plan_is_idempotent(self):
        again = td.plan(self.new_lay, self.new_arr, roles_by_number(self.new_lay, **LIVE))
        self.assertEqual(again, (self.new_lay, self.new_arr))

    def test_describe_names_the_changes(self):
        text = "\n".join(td.describe(self.arr, self.new_arr))
        self.assertIn("view 1 panels", text)
        self.assertIn("w11913", text)


class StaleFramingIsFixed(unittest.TestCase):
    def test_panels_right_framing_missing_chrome(self):
        """After a relaunch TrellisWM put Chrome back in the panel but left it out of the framing."""
        lay, arr = fixture("laptop-fixed")
        lay["framings"]["2"] = [sid(lay, 4454)]
        arr["framings"]["2"] = ["w4454"]
        new_lay, new_arr = td.plan(lay, arr, roles_by_number(lay, **LIVE))
        self.assertEqual(new_arr["framings"]["2"], ["w923", "w4454"])
        self.assertEqual(new_arr["doc"], arr["doc"])
        self.assertEqual(td.describe(arr, new_arr), ["view 2 framing: ['w4454'] -> ['w923', 'w4454']"])


class TargetsLeaveOtherPanels(unittest.TestCase):
    def test_target_in_a_later_tabbed_panel_is_pulled_out(self):
        lay, arr = fixture("laptop-fixed")
        roles = roles_by_number(lay, **dict(LIVE, archerC=262))  # pretend Messages w262 is the Archer Chrome
        new_lay, new_arr = td.plan(lay, arr, roles)
        all_views = [v for r in new_arr["doc"]["root"]["children"][3:] for v in td.tree_ids(r)]
        self.assertNotIn("w262", all_views)
        self.assertEqual(rows(new_arr)[1], [["w262"], ["w4454"]])
        self.assertIn(["w923"], [f["panel"]["views"] for f in new_arr["doc"]["floating"]])


class PickRoles(unittest.TestCase):
    def test_live_fixed_picks_current_windows(self):
        lay, _ = fixture("laptop-fixed")
        roles, missing = td.pick_roles(lay, SESSIONS, alive)
        self.assertEqual(missing, [])
        self.assertEqual(roles, roles_by_number(lay, **LIVE))

    def test_prefers_window_in_its_row_over_lower_number(self):
        lay, _ = fixture("laptop-tabbed-panel")  # two Archer Chromes: w923 (view 1 row), w11913 (view 2 row)
        roles, _ = td.pick_roles(lay, SESSIONS, alive)
        self.assertEqual(lay["seats"][roles["archerC"]]["number"], 11913)

    def test_dead_and_imported_seats_are_skipped(self):
        lay, _ = fixture("laptop-tabbed-panel")
        dead_pid = lay["seats"][sid(lay, 11913)]["pid"] = 99999
        roles, _ = td.pick_roles(lay, SESSIONS, lambda pid: pid != dead_pid)
        self.assertEqual(lay["seats"][roles["archerC"]]["number"], 923)

    def test_missing_session_is_reported(self):
        lay, _ = fixture("laptop-fixed")
        _, missing = td.pick_roles(lay, {"personal": [960]}, alive)
        self.assertEqual(missing, ["archer", "golfbert"])


if __name__ == "__main__":
    unittest.main()
