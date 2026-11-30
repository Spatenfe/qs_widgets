#!/usr/bin/env python3
"""JUPITER (JSC) status collector for the Quickshell bar.

Prints one JSON line. Never starts a new SSH connection: node data is only read
through an already-open ControlMaster (2FA login), see ~/.ssh/config.
"""
import glob
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

API = "https://status.jsc.fz-juelich.de/api/"
SERVICE_IDS = [49]  # JUPITER Booster only (68 = JUPITER Cluster, AMD "turin" CPU nodes)
LOGIN_HOSTS = {"login06": "login06.jupiter.fz-juelich.de", "login02": "login02.jupiter.fz-juelich.de"}
SSH_HOSTS = ["jupiter", "jupiter2"]
PUBLIC_MAX_AGE = 300
AMBER_WINDOW = timedelta(hours=48)
HEALTH_LABELS = {0: "Healthy", 10: "Annotation", 20: "Minor", 30: "Medium", 40: "Major", 50: "Critical"}
REMOTE_CMD = ("sinfo -h -o '%P|%F'; echo @@@; scontrol show reservation -o; echo @@@; squeue -u $USER -h -o %T; "
              "echo @@@; sacct -u $USER -X -n -P -S now-12hours -E now -o State,End")


def parse_time(s):
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


# --- Slurm parsing ---------------------------------------------------------------------

def parse_sinfo(text):
    parts = []
    for line in text.splitlines():
        line = line.strip()
        if "|" not in line:
            continue
        name, counts = line.split("|", 1)
        try:
            a, i, o, t = (int(x) for x in counts.split("/"))
        except ValueError:
            continue
        default = name.endswith("*")
        name = name.rstrip("*")
        # Partitions over the same node set (booster, booster-large, ...) collapse into one entry
        same = next((p for p in parts if (p["alloc"], p["idle"], p["other"], p["total"]) == (a, i, o, t)), None)
        if same:
            if default:  # the default partition names the group
                same["aliases"].append(same["name"])
                same["name"], same["default"] = name, True
            else:
                same["aliases"].append(name)
            continue
        parts.append({"name": name, "default": default, "aliases": [],
                      "alloc": a, "idle": i, "other": o, "total": t})
    return parts


def parse_reservations(text, now_local=None):
    """Maintenance reservations and ones that have not started yet (long-running ones are noise)."""
    now_local = now_local or datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    res = []
    for line in text.splitlines():
        if "ReservationName=" not in line:
            continue
        kv = dict(tok.split("=", 1) for tok in line.split() if "=" in tok)
        if "MAINT" not in kv.get("Flags", "").split(",") and kv.get("StartTime", "") <= now_local:
            continue
        res.append({"name": kv.get("ReservationName"), "start": kv.get("StartTime"),
                    "end": kv.get("EndTime"), "nodes": kv.get("Nodes")})
    return res


def parse_squeue(text):
    states = [l.strip() for l in text.splitlines() if l.strip()]
    return {"running": states.count("RUNNING"), "pending": states.count("PENDING")}


def parse_sacct(text, since_local=None):
    """Jobs that ended since since_local (default: 12 h ago), by outcome. Input: `sacct -P -o State,End`."""
    since_local = since_local or (datetime.now() - timedelta(hours=12)).strftime("%Y-%m-%dT%H:%M:%S")
    out = {"completed": 0, "failed": 0, "cancelled": 0}
    for line in text.splitlines():
        if "|" not in line:
            continue
        state, end = line.split("|", 1)
        if end.strip() in ("", "Unknown", "None") or end.strip() < since_local:
            continue
        state = state.split()[0] if state.strip() else ""
        if state == "COMPLETED":
            out["completed"] += 1
        elif state == "CANCELLED":
            out["cancelled"] += 1
        elif state in ("FAILED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "BOOT_FAIL", "DEADLINE", "PREEMPTED"):
            out["failed"] += 1
    return out


# --- Public status ---------------------------------------------------------------------

def filter_incidents(raw, service_ids, now):
    out = []
    for inc in raw:
        if inc.get("resolved") or not set(inc.get("affected_services", [])) & set(service_ids):
            continue
        start, end = parse_time(inc.get("start_time")), parse_time(inc.get("end_time"))
        if start is None:
            continue
        if start > now:
            state = "upcoming"
        elif end is None or end > now:
            state = "active"
        else:
            continue
        out.append({"id": inc["id"], "type": inc.get("incident_type"), "severity": inc.get("incident_severity", 0),
                    "start": inc.get("start_time"), "end": inc.get("end_time"),
                    "title": inc.get("short_description", ""), "state": state,
                    "service_ids": [s for s in inc["affected_services"] if s in service_ids]})
    out.sort(key=lambda i: (i["state"] != "active", i["start"]))
    return out


def filter_services(raw, service_ids):
    return [{"id": s["id"], "name": s["name"], "health": s.get("health", 0),
             "health_label": HEALTH_LABELS.get(s.get("health", 0), str(s.get("health"))),
             "next_maintenance": s.get("next_maintenance") or None}
            for s in raw if s.get("id") in service_ids]


def classify(services, incidents, login, now):
    if login and not any(login.values()):
        return "red", "No login node reachable"
    for inc in sorted(incidents, key=lambda i: parse_time(i["start"]), reverse=True):  # most recent first
        if inc["state"] == "active" and inc["type"] in ("MAINT", "FAIL"):
            return "red", ("Maintenance: " if inc["type"] == "MAINT" else "Outage: ") + inc["title"]
    for inc in incidents:
        if inc["state"] == "upcoming" and inc["type"] == "MAINT" and parse_time(inc["start"]) - now <= AMBER_WINDOW:
            return "amber", "Maintenance soon: " + inc["title"]
    for s in services:
        nm = parse_time(s.get("next_maintenance"))
        if nm and now <= nm <= now + AMBER_WINDOW:
            return "amber", f"{s['name']} maintenance soon"
    for inc in incidents:
        if inc["state"] == "active" and inc["type"] != "ANNOT" and (inc["type"] == "DEG" or inc["severity"] >= 20):
            return "amber", inc["title"]
    return "green", "All good"


def fetch_json(path):
    req = urllib.request.Request(API + path + "?format=json", headers={"User-Agent": "quickshell-jupiter-status"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def load_public(fetch, cache_dir, now, force=False):
    cache = os.path.join(cache_dir, "public.json")
    cached = None
    try:
        with open(cache) as f:
            cached = json.load(f)
    except (OSError, ValueError):
        pass
    if cached and not force and time.time() - cached.get("fetched", 0) < PUBLIC_MAX_AGE:
        return {**cached, "public_ok": True}
    try:
        data = {"services": fetch("services/"), "incidents": fetch("incidents/"), "fetched": time.time()}
        os.makedirs(cache_dir, exist_ok=True)
        tmp = cache + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, cache)
        return {**data, "public_ok": True}
    except Exception:
        if cached:
            return {**cached, "public_ok": False}
        return {"services": [], "incidents": [], "fetched": 0, "public_ok": False}


# --- Login / SSH -----------------------------------------------------------------------

def probe_login():
    out = {}
    for name, host in LOGIN_HOSTS.items():
        try:
            socket.create_connection((host, 22), 5).close()
            out[name] = True
        except OSError:
            out[name] = False
    return out


def default_run(argv, timeout):
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)


def default_sockets_for(host, run=default_run):
    """Existing ControlMaster sockets for host: the ~/.ssh/config ControlPath plus
    kitty's `kitten ssh` masters (/run/user/UID/kssh-<pid>-<%C hash>)."""
    try:
        cfg = run(["ssh", "-G", host], 5).stdout
    except (subprocess.TimeoutExpired, OSError):
        return []
    path = next((l.split(None, 1)[1] for l in cfg.splitlines() if l.startswith("controlpath ")), None)
    if not path or path == "none":
        return []
    digest = os.path.basename(path)
    candidates = [path] + sorted(glob.glob(f"/run/user/{os.getuid()}/kssh-*-{digest}"))
    return [c for c in candidates if os.path.exists(c)]


def collect_ssh(run=default_run, sockets_for=default_sockets_for):
    result = {"ssh_ok": False, "ssh_host": None, "ssh_error": "no open SSH session"}
    for host in SSH_HOSTS:
        sock = None
        for cand in sockets_for(host):
            try:
                if run(["ssh", "-O", "check", "-o", f"ControlPath={cand}", host], 5).returncode == 0:
                    sock = cand
                    break
            except (subprocess.TimeoutExpired, OSError):
                continue
        if sock is None:
            continue
        try:
            p = run(["ssh", "-o", "ControlMaster=no", "-o", "BatchMode=yes", "-o", f"ControlPath={sock}",
                     host, REMOTE_CMD], 20)
        except subprocess.TimeoutExpired:
            return {**result, "ssh_host": host, "ssh_error": "timeout"}
        sections = (p.stdout.split("@@@\n") + ["", "", "", ""])[:4]
        partitions = parse_sinfo(sections[0])
        if not partitions:
            return {**result, "ssh_host": host, "ssh_error": (p.stderr.strip() or f"rc {p.returncode}")[:200]}
        return {"ssh_ok": True, "ssh_host": host, "ssh_error": None, "partitions": partitions,
                "reservations": parse_reservations(sections[1]), "jobs": parse_squeue(sections[2]),
                "finished": parse_sacct(sections[3])}
    return result


def main(argv):
    now = datetime.now(timezone.utc)
    cache_dir = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "jupiter-status")
    pub = load_public(fetch_json, cache_dir, now, force="--force-public" in argv)
    services = filter_services(pub["services"], SERVICE_IDS)
    incidents = filter_incidents(pub["incidents"], SERVICE_IDS, now)
    login = probe_login()
    try:
        ssh = collect_ssh()
    except Exception as e:  # never break the JSON output
        ssh = {"ssh_ok": False, "ssh_host": None, "ssh_error": str(e)[:200]}
    status, reason = classify(services, incidents, login, now)
    out = {"now": now.isoformat(), "public_ok": pub["public_ok"],
           "public_age_s": int(time.time() - pub["fetched"]) if pub["fetched"] else None,
           "services": services, "incidents": incidents, "login": login,
           "partitions": [], "reservations": [], "jobs": None, "finished": None,
           **ssh, "status": status, "status_reason": reason}
    print(json.dumps(out))


if __name__ == "__main__":
    main(sys.argv[1:])
