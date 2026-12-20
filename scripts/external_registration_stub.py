"""Hosted registration fixture. No provider, PATH discovery or shell evaluation."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys


def require(condition):
    if not condition:
        raise ValueError("fixture refused")


def event(label):
    with Path(os.environ["RECEIPTS"]).open("a") as output:
        print(label, file=output)


def client(name, plan):
    require(name in {"claude", "codex"} and plan["client"] == name)
    require(Path(__file__).resolve() == Path(plan["program"]))
    require(plan["action"] in {"setup", "register", "whoami", "usage"})
    action = plan["action"]
    commands = []
    if action == "setup":
        lines = plan["prompt"].splitlines()
        url = plan["url"]
        require(re.fullmatch(r"http://127\.0\.0\.1:\d+/api/v1/orgs/alpha/external/helper", url))
        require(lines[3] == "curl -fsS -o hr-agent " + url)
        require(re.fullmatch(r"sh hr-agent register hrsetup_[A-Z2-7]{26}", lines[4]))
        require(lines[:3] == ["Set up HappyRanch access for this project folder. Run these two commands",
                              "exactly, one at a time, from this folder:", ""])
        require(lines[5:] == ["", "Then tell me the organization, name and ID it prints. Do not print or copy the",
                              "contents of the .happyranch folder. If a command is refused, stop and tell me."])
        commands = [line.split() for line in lines[3:5]]
    else:
        commands = [["sh", "hr-agent", "bad" if action == "usage" else action]]
    event(name + "-" + action)
    for command in commands:
        require(command[0] in {"curl", "sh"})
        event(command[0])
        result = subprocess.run(command, stdin=subprocess.DEVNULL, timeout=50)
        event("exit-" + str(result.returncode))
        if result.returncode:
            return result.returncode
    return 0


def utility(name, args):
    # Observe the actual curl invocation and delegate every normal operation
    # to a fixed system executable. No arguments enter the receipt.
    fault = os.environ.get("CUT")
    require(all("hrext_" not in arg and "hrsetup_" not in arg for arg in args))
    if name == "cat":
        if fault == "partial" and args == ["AGENTS.md"]:
            # Stop during publication of an existing file without markers.
            with subprocess.Popen(["/bin/cat", *args], stdout=subprocess.PIPE) as cat:
                piece = cat.stdout.read(1)
                require(piece and cat.wait(timeout=3) == 0)
                os.write(1, piece)
            require(os.fstat(1).st_size > 1)
            event("partial")
            os.kill(os.getppid(), signal.SIGTERM)
            return 1
        os.execv("/bin/cat", ["cat", *args])
    if name == "curl":
        route = args[-1].partition("/external/")[2]
        require(route in {"helper", "register", "me", "me/confirm"})
        require(re.fullmatch(r"http://127\.0\.0\.1:\d+/api/v1/orgs/[a-z0-9-]+/external/.*", args[-1]))
        if route in {"me", "me/confirm"}:
            require(args[args.index("-H")+1] == "@.happyranch/auth")
            event("header-file")
        if route == "register":
            target = Path(args[args.index("-o")+1])
            require(target.parent.stat().st_mode & 0o777 == 0o700 and not target.exists())
            mask = os.umask(0o077)
            require(mask == 0o077)
            if fault == "short":
                result = subprocess.run(["/usr/bin/curl", *args], timeout=20)
                require(result.returncode != 0 and 0 < target.stat().st_size < 72)
                event("short-transfer")
                return result.returncode
            if fault == "save":
                target.touch(mode=0o400)
                require(not os.access(target, os.W_OK))
                try:
                    result = subprocess.run(["/usr/bin/curl", *args], timeout=20)
                    require(result.returncode == 23)
                    event("save-refused")
                    return result.returncode
                finally:
                    target.chmod(0o600)
        event("curl-" + route)
        os.execv("/usr/bin/curl", ["curl", *args])
    require(name == "mv" and len(args) == 2)
    source, dest = map(Path, args)
    before = source.stat()
    require(stat.S_ISREG(before.st_mode))
    if dest.name == "auth":
        require(not dest.exists() and before.st_mode & 0o777 == 0o600)
        require(re.fullmatch(rb"Authorization: Bearer hrext_[A-Za-z0-9_-]{43}\n", source.read_bytes()))
    blocked = dest.name == fault
    parent_mode = stat.S_IMODE(dest.parent.stat().st_mode)
    if blocked:
        dest.parent.chmod(0o500)
    try:
        result = subprocess.run(["/bin/mv", *args], timeout=5)
    finally:
        if blocked:
            dest.parent.chmod(parent_mode)
    if blocked:
        require(result.returncode and source.exists())
        event("rename-refused")
        return result.returncode
    require(result.returncode == 0 and not source.exists())
    require(os.path.samestat(before, dest.stat()))
    if dest.name == "auth":
        event("atomic-auth")
    if fault == "between" and dest.name == "AGENTS.md":
        event("between")
        os.kill(os.getppid(), signal.SIGTERM)
    return 0


if __name__ == "__main__":
    try:
        tool = Path(__file__).name
        if tool in {"claude", "codex"}:
            code = client(tool, json.load(sys.stdin))
        else:
            code = utility(tool, sys.argv[1:])
    except Exception:
        code = 90
    sys.exit(code)
