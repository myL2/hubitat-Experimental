#!/usr/bin/env python3
"""Push a source file to a hub through the Dev Bridge in chunks (Bridge 1.3.0+).

The Hubitat cloud relay drops requests over 128 KB, so the file is staged in the hub's
File Manager in pieces, then saved as app/driver/library code (or as the Bridge itself).

  bridge_push.py <base> <token> driver <id> drivers/Tuya/Foo.groovy    # update code <id>
  bridge_push.py <base> <token> driver new  drivers/Tuya/Foo.groovy    # create
  bridge_push.py <base> <token> self   -    apps/DevBridge/DevBridge.groovy

<base> is the Bridge REST base, e.g. https://cloud.hubitat.com/api/<hubUID>/apps/<id>
"""
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request

CHUNK = 90_000  # bytes; stays under the relay limit with headroom


def call(method, url, token, body=None):
    req = urllib.request.Request(url, data=body, method=method,
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "text/plain; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")
        try:
            return json.loads(text)
        except ValueError:
            return {"success": False, "error": f"HTTP {e.code}: {text[:300]}"}


def chunks(data):
    # Split on line ends so no chunk cuts a multi-byte character.
    start = 0
    while start < len(data):
        end = min(start + CHUNK, len(data))
        if end < len(data):
            nl = data.rfind(b"\n", start, end)
            if nl > start:
                end = nl + 1
        yield start, data[start:end]
        start = end


def main():
    if len(sys.argv) != 6:
        sys.exit(__doc__)
    base, token, kind, code_id, path = sys.argv[1:]
    base = base.rstrip("/")
    data = open(path, "rb").read()
    md5 = hashlib.md5(data).hexdigest()
    name = "push-" + md5[:12]

    for offset, part in chunks(data):
        r = call("PUT", f"{base}/upload/{name}?offset={offset}", token, part)
        if not r.get("success"):
            sys.exit(f"upload failed at offset {offset}: {r}")
        print(f"staged {r['size']}/{len(data)} bytes")
    if r.get("md5") != md5:
        sys.exit(f"staged md5 {r.get('md5')} != local {md5}")

    q = f"upload={name}&md5={md5}"
    if kind == "self":
        r = call("PUT", f"{base}/self?{q}", token)
        print(json.dumps(r, indent=1)[:1500])
        sys.exit(0 if r.get("success") else 1)
    if code_id == "new":
        r = call("POST", f"{base}/code/{kind}?{q}&async=true", token)
    else:
        r = call("PUT", f"{base}/code/{kind}/{code_id}?{q}&async=true", token)
    if not r.get("success"):
        sys.exit(f"save not scheduled: {r}")
    # Compiling a big source outlasts the relay, so the Bridge saves in the background.
    for _ in range(60):
        time.sleep(5)
        job = call("GET", f"{base}/savejob", token)
        if job.get("phase") in ("done", "failed"):
            print(json.dumps(job, indent=1)[:1500])
            sys.exit(0 if job["phase"] == "done" else 1)
        print("saving:", job.get("phase"))
    sys.exit("save still running after 5 min; check GET /savejob")

if __name__ == "__main__":
    main()
