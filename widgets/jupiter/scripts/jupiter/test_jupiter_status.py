import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jupiter_status as js  # noqa: E402

NOW = datetime.fromisoformat("2026-11-30T19:00:00+01:00")


def inc(id, typ, sev, start, end, resolved=False, services=(49,), title="t"):
    return {"id": id, "incident_type": typ, "incident_severity": sev, "start_time": start, "end_time": end,
            "resolved": resolved, "affected_services": list(services), "short_description": title}


FIXTURES = [
    inc(1132, "ANNOT", 10, "2025-05-09T15:35:53+02:00", None, services=(49, 68)),
    inc(1492, "MAINT", 40, "2026-11-30T09:00:00+01:00", "2026-12-14T18:00:00+01:00"),
    inc(1493, "MAINT", 50, "2026-12-07T09:00:00+01:00", "2026-12-14T18:00:00+01:00", services=(68,)),
    inc(1489, "FAIL", 40, "2026-11-24T16:18:00+01:00", "2026-11-24T16:50:00+01:00", resolved=True),
    inc(9999, "FAIL", 50, "2026-11-30T10:00:00+01:00", None, services=(12,)),
]
UP = {"login06": True, "login02": True}


class Proc:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


class Parse(unittest.TestCase):
    def test_parse_sinfo(self):
        p = js.parse_sinfo("all|10/5/1/16\nbooster*|900/50/10/960\n")
        self.assertEqual(p[1], {"name": "booster", "default": True, "aliases": [],
                                "alloc": 900, "idle": 50, "other": 10, "total": 960})
        self.assertFalse(p[0]["default"])

    def test_parse_sinfo_collapses_aliases(self):
        p = js.parse_sinfo("booster*|1948/17/3919/5884\nbooster-large|1948/17/3919/5884\nturin|100/260/222/582\n"
                           "turin-large|100/260/222/582\n")
        self.assertEqual([(x["name"], x["default"], x["aliases"]) for x in p],
                         [("booster", True, ["booster-large"]), ("turin", False, ["turin-large"])])
        p = js.parse_sinfo("all|1/1/0/2\nmain*|1/1/0/2\n")
        self.assertEqual((p[0]["name"], p[0]["default"], p[0]["aliases"]), ("main", True, ["all"]))

    def test_parse_sinfo_no_default(self):
        self.assertTrue(all(not p["default"] for p in js.parse_sinfo("a|1/1/0/2\nb|0/2/0/2\n")))

    def test_parse_reservations(self):
        line = ("ReservationName=maint StartTime=2026-12-07T09:00:00 EndTime=2026-12-14T18:00:00 "
                "Duration=7-09:00:00 Nodes=jpbo-[001-960] NodeCnt=960 Flags=MAINT,IGNORE_JOBS\n"
                "ReservationName=develbooster StartTime=2026-06-19T15:50:55 EndTime=2027-06-19T15:50:55 "
                "Nodes=jpbo-101-[01-08] Flags=SPEC_NODES\n"
                "ReservationName=bigrun StartTime=2026-12-02T08:00:00 EndTime=2026-12-02T20:00:00 "
                "Nodes=jpbo-[001-100] Flags=SPEC_NODES\n")
        got = js.parse_reservations(line, now_local="2026-11-30T19:00:00")
        self.assertEqual([r["name"] for r in got], ["maint", "bigrun"])
        self.assertEqual(got[0], {"name": "maint", "start": "2026-12-07T09:00:00",
                                  "end": "2026-12-14T18:00:00", "nodes": "jpbo-[001-960]"})
        self.assertEqual(js.parse_reservations("No reservations in the system\n"), [])

    def test_parse_squeue(self):
        self.assertEqual(js.parse_squeue("RUNNING\nPENDING\nPENDING\n"), {"running": 1, "pending": 2})
        self.assertEqual(js.parse_squeue(""), {"running": 0, "pending": 0})


    def test_parse_sacct(self):
        text = ("COMPLETED|2026-11-30T18:00:00\nCOMPLETED|2026-11-30T05:00:00\nFAILED|2026-11-30T12:00:00\n"
                "TIMEOUT|2026-11-30T13:00:00\nCANCELLED by 31919|2026-11-30T19:06:38\nPENDING|Unknown\n"
                "RUNNING|Unknown\n")
        self.assertEqual(js.parse_sacct(text, since_local="2026-11-30T07:00:00"),
                         {"completed": 1, "failed": 2, "cancelled": 1})
        self.assertEqual(js.parse_sacct(""), {"completed": 0, "failed": 0, "cancelled": 0})


class Classify(unittest.TestCase):
    def test_filter_incidents(self):
        got = {i["id"]: i["state"] for i in js.filter_incidents(FIXTURES, [49, 68], NOW)}
        self.assertEqual(got, {1132: "active", 1492: "active", 1493: "upcoming"})

    def test_classify_red_active_maint(self):
        incs = js.filter_incidents(FIXTURES, [49, 68], NOW)
        self.assertEqual(js.classify([], incs, UP, NOW)[0], "red")

    def test_classify_red_login_down(self):
        self.assertEqual(js.classify([], [], {"login06": False, "login02": False}, NOW)[0], "red")

    def test_classify_amber_upcoming(self):
        def at(h):
            start = (NOW + timedelta(hours=h)).isoformat()
            return js.filter_incidents([inc(1, "MAINT", 30, start, None)], [49], NOW)
        self.assertEqual(js.classify([], at(30), UP, NOW)[0], "amber")
        self.assertEqual(js.classify([], at(72), UP, NOW)[0], "green")

    def test_classify_annot_ignored(self):
        incs = js.filter_incidents(FIXTURES[:1], [49, 68], NOW)
        self.assertEqual(js.classify([], incs, UP, NOW)[0], "green")


class Public(unittest.TestCase):
    def test_public_fetch_failure_uses_cache(self):
        def boom(path):
            raise urllib.error.URLError("down")
        with tempfile.TemporaryDirectory() as d:
            r = js.load_public(boom, d, NOW)
            self.assertEqual((r["services"], r["public_ok"]), ([], False))
            ok = js.load_public(lambda p: [{"id": 49}], d, NOW, force=True)
            self.assertTrue(ok["public_ok"])
            r = js.load_public(boom, d, NOW, force=True)
            self.assertEqual((r["services"], r["public_ok"]), ([{"id": 49}], False))


class Ssh(unittest.TestCase):
    def test_collect_ssh_no_master(self):
        calls = []
        def run(argv, timeout):
            calls.append(argv)
            return Proc(255)
        # stale socket file: only -O check is tried, nothing else
        self.assertFalse(js.collect_ssh(run, lambda h: ["/s"])["ssh_ok"])
        self.assertTrue(all("-O" in c for c in calls))
        self.assertEqual(len(calls), 2)
        # no socket at all: ssh is never invoked
        calls.clear()
        self.assertFalse(js.collect_ssh(run, lambda h: [])["ssh_ok"])
        self.assertEqual(calls, [])

    def test_collect_ssh_timeout(self):
        def run(argv, timeout):
            if "-O" in argv:
                return Proc(0)
            raise subprocess.TimeoutExpired(argv, timeout)
        r = js.collect_ssh(run, lambda h: ["/s"])
        self.assertFalse(r["ssh_ok"])
        self.assertIn("timeout", r["ssh_error"])

    def test_collect_ssh_ok(self):
        calls = []
        def run(argv, timeout):
            calls.append(argv)
            if "-O" in argv:
                return Proc(0)
            return Proc(0, "booster*|900/50/10/960\n@@@\nNo reservations in the system\n@@@\nRUNNING\n"
                           "@@@\nCOMPLETED|2999-01-01T00:00:00\n")
        r = js.collect_ssh(run, lambda h: ["/run/user/1000/kssh-1-abc"])
        self.assertTrue(r["ssh_ok"])
        self.assertEqual(r["ssh_host"], "jupiter")
        self.assertEqual(r["partitions"][0]["idle"], 50)
        self.assertEqual(r["jobs"], {"running": 1, "pending": 0})
        self.assertEqual(r["finished"], {"completed": 1, "failed": 0, "cancelled": 0})
        self.assertIn("ControlMaster=no", calls[1])
        self.assertIn("BatchMode=yes", calls[1])
        self.assertIn("ControlPath=/run/user/1000/kssh-1-abc", calls[1])


if __name__ == "__main__":
    unittest.main()
