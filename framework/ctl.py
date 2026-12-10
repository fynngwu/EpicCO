#!/usr/bin/env python3
"""Send one request to the project's evaluation service and print its answer. Run from the project directory:
    python3 tools/ctl.py <command> [arguments...]
The call blocks until the answer is ready (an evaluation takes several minutes); run it in the foreground."""
import json
import os
import re
import sys
import time

box = os.path.join(os.getcwd(), "box")
if not os.path.isdir(os.path.join(box, "req")):
    sys.exit("run this from the project directory (the one that contains box/ and tools/)")
args = sys.argv[1:] or ["help"]
if args[0] == "result":
    if len(args) != 2 or not re.fullmatch(r"\d+_\d+", args[1]):
        sys.exit("usage: ctl.py result <evaluation-request-id>")
    rid = args[1]
    result = os.path.join(box, "res", rid + ".json")
    pending = os.path.isfile(os.path.join(box, "req", rid + ".json"))
    if os.path.isfile(result):
        with open(result) as f:
            reply = json.load(f)
        print(reply.get("text", ""))
        sys.exit(int(reply.get("rc", 0)))
    if pending:
        print("Evaluation " + rid + " is queued or running.")
        sys.exit(0)
    sys.exit("No request or response remains for " + rid + ". Check status and runs/ for the evaluation report.")

detached = len(args) > 1 and args[0] in ("eval", "diagnose") and args[1] == "--async"
if detached:
    args.pop(1)
rid = "%d_%d" % (time.time_ns(), os.getpid())
tmp = os.path.join(box, "req", rid + ".tmp")
with open(tmp, "w") as f:
    json.dump({"cmd": args[0], "args": args[1:]}, f)
os.replace(tmp, os.path.join(box, "req", rid + ".json"))
if detached:
    print("Evaluation " + rid + " submitted. Check with: python3 tools/ctl.py result " + rid)
    sys.exit(0)
res = os.path.join(box, "res", rid + ".json")
t0 = time.time()
while not os.path.exists(res):
    time.sleep(1.0)
    if time.time() - t0 > 3 * 3600:
        sys.exit("no answer from the evaluation service after 3 hours")
with open(res) as f:
    d = json.load(f)
os.remove(res)
print(d.get("text", ""))
sys.exit(int(d.get("rc", 0)))
