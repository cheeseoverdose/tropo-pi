#!/usr/bin/env python3
# test_gps_store.py - the Pi's copy of the radio's GPS data (pi/gps_store.py): points into days, and days deleted on
# the panel: gone from the copy, days next to each other as one span of time kept for each radio the Pi has copied
# from until that radio has deleted it, that radio's points in the span not taken meanwhile, and the nudge the panel
# leaves for the cable's owner.
#
#   python3 -m unittest discover -s tests

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pi"))
import gps_store  # noqa: E402


def walk(day, hour, n, lat=-37.67, step=20):
    """n points from hour o'clock on a local day ("2026-12-20"), 20 s apart, a little further north each"""
    t0 = gps_store.day_span(day)[0] + hour * 3600
    return [{"lat": lat + i * 1e-4, "lon": 175.14, "time": t0 + i * step, "alt": 30 + i, "seg": i == 0}
            for i in range(n)]


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s = gps_store.Store(os.path.join(self.tmp.name, "gps.db"))
        self.addCleanup(self.s.close)
        self.days = ["2026-12-10", "2026-12-11", "2026-12-13", "2026-12-14", "2026-12-20"]
        self.pts = {d: walk(d, 9, 30) for d in self.days}
        for d in self.days:
            self.assertEqual(self.s.add_points(self.pts[d], "r1"), 30)
        self.s.put("place:r1", [3, 40])

    def listed(self):
        return [d["day"] for d in self.s.summary()["days"]]

    def test_days(self):
        self.assertEqual(self.listed(), self.days[::-1])        # newest first
        self.assertEqual(self.s.summary()["points"], 150)
        self.assertEqual(self.s.add_points(self.pts[self.days[0]], "r1"), 0)    # the same points again: none new
        self.assertEqual(self.s.radios(), ["r1"])

    def test_delete(self):
        """A day gone from the copy; the time its points spanned kept for the radio; nothing for a day not there"""
        out = self.s.delete_days(["2026-12-20", "2026-01-01"], now=1000.0)
        self.assertEqual(out, {"days": 1, "points": 30, "spans": 1})
        self.assertEqual(self.listed(), self.days[:4][::-1])
        self.assertEqual(self.s.summary()["points"], 120)
        self.assertEqual(self.s.day_points("2026-12-20"), [])
        p = self.pts["2026-12-20"]
        self.assertEqual(self.s.forgets("r1"), [(1, p[0]["time"], p[-1]["time"] + 1, 1)])
        self.assertEqual(self.s.forgets(), self.s.forgets("r1"))
        self.assertEqual(self.s.forgets("another"), [])
        self.assertEqual(self.s.delete_days(["2026-12-20"]), {"days": 0, "points": 0, "spans": 0})

    def test_runs(self):
        """Days next to each other in the copy go as one span, whatever the calendar has between them; a day kept
        between two splits them"""
        out = self.s.delete_days(["2026-12-11", "2026-12-13", "2026-12-20"])
        self.assertEqual(out, {"days": 3, "points": 90, "spans": 2})
        self.assertEqual(self.listed(), ["2026-12-14", "2026-12-10"])
        a, b, c = self.pts["2026-12-11"], self.pts["2026-12-13"], self.pts["2026-12-20"]
        self.assertEqual([f[1:] for f in self.s.forgets("r1")],
                         [(a[0]["time"], b[-1]["time"] + 1, 2), (c[0]["time"], c[-1]["time"] + 1, 1)])

    def test_not_taken_back(self):
        """Until the radio has deleted the span, its points there aren't taken (a copy from its oldest again); after,
        they would be: it has none. Another radio's are its own"""
        self.s.delete_days(["2026-12-13"])
        fid = self.s.forgets("r1")[0][0]
        again = self.pts["2026-12-13"] + walk("2026-12-13", 15, 5)      # the same day's later walk: not in the span
        self.assertEqual(self.s.add_points(again, "r1"), 5)
        self.assertEqual(len(self.s.day_points("2026-12-13")), 5)
        self.assertEqual(self.s.add_points(self.pts["2026-12-13"]), 0)             # whoever it comes from
        self.assertEqual(self.s.add_points(self.pts["2026-12-13"][:3], "r2"), 3)   # a radio not asked to delete it
        self.s.forgot("r1", fid)
        self.assertEqual(self.s.forgets(), [])
        self.assertEqual(self.s.add_points(self.pts["2026-12-13"][3:6], "r1"), 3)

    def test_each_radio(self):
        """Kept for every radio the Pi has copied from, until each has deleted it"""
        self.s.put("place:r2", None)
        self.s.delete_days(["2026-12-10"])
        fid = self.s.forgets("r2")[0][0]
        self.assertEqual(self.s.forgets("r1")[0][0], fid)
        self.s.forgot("r1", fid)
        self.assertEqual((self.s.forgets("r1"), len(self.s.forgets("r2")), len(self.s.forgets())), ([], 1, 1))
        self.s.forgot("r2", fid)
        self.s.forgot("r2", fid)                                # asked twice: nothing more
        self.assertEqual(self.s.forgets(), [])

    def test_waiting(self):
        """What still waits for a radio, as the panel says it: from the one on the cable, and from any other, which
        isn't waited for aloud after 90 days (it is still asked if it comes back)"""
        none = {"days": 0, "spans": 0}
        self.assertEqual(self.s.waiting("r1"), {"here": none, "away": none})
        self.s.put("place:r2", None)
        self.s.delete_days(["2026-12-10", "2026-12-11"], now=1000.0)
        self.s.delete_days(["2026-12-20"], now=2000.0)
        both = {"days": 3, "spans": 2}
        self.assertEqual(self.s.waiting("r1", now=3000.0), {"here": both, "away": both})    # r2 hasn't either
        self.assertEqual(self.s.waiting(None, now=3000.0), {"here": none, "away": both})
        for fid, _, _, _ in self.s.forgets("r2"):
            self.s.forgot("r2", fid)
        self.assertEqual(self.s.waiting("r1", now=3000.0), {"here": both, "away": none})
        self.assertEqual(self.s.waiting("r2", now=3000.0), {"here": none, "away": both})
        self.assertEqual(self.s.waiting(None, now=1000.0 + 90 * 86400 + 1), {"here": none, "away": {"days": 1, "spans": 1}})
        self.assertEqual(self.s.waiting("r1", now=1e9), {"here": both, "away": none})       # here: however old
        self.assertEqual(len(self.s.forgets("r1")), 2)                                      # and still asked

    def test_no_radio(self):
        """A copy from no radio the Pi knows (a store put there): the day goes, nothing is kept"""
        self.s.db.execute("DELETE FROM meta")
        self.s.db.commit()
        self.assertEqual(self.s.delete_days(["2026-12-10"])["days"], 1)
        self.assertEqual(self.s.forgets(), [])

    def test_all(self):
        out = self.s.delete_days(self.days)
        self.assertEqual(out, {"days": 5, "points": 150, "spans": 1})
        self.assertEqual((self.listed(), self.s.summary()["points"]), ([], 0))
        self.assertEqual(self.s.forgets("r1")[0][1:], (self.pts[self.days[0]][0]["time"],
                                                       self.pts[self.days[-1]][-1]["time"] + 1, 5))

    def test_nudge(self):
        path = os.path.join(self.tmp.name, "nudge")
        with mock.patch.object(gps_store, "NUDGE", path):
            self.assertFalse(gps_store.nudged())
            gps_store.nudge()
            self.assertTrue(gps_store.nudged())
            self.assertFalse(gps_store.nudged())
        with mock.patch.object(gps_store, "NUDGE", os.path.join(self.tmp.name, "none", "nudge")):
            gps_store.nudge()                                   # no bridge's folder here: nothing, quietly
            self.assertFalse(gps_store.nudged())


if __name__ == "__main__":
    unittest.main()
