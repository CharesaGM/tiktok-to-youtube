import base64, contextlib, glob, hashlib, io, os, runpy, sys
from cryptography.fernet import Fernet

seed = os.environ["VAULT_KEY"]
F = Fernet(base64.urlsafe_b64encode(hashlib.sha256(seed.encode()).digest()))
V = "vault"
DATA = ["catalogue.json", "uploaded.json", "pinned.json", "audit.json", "stats_snapshot.json", "shorts.json",
        "facebook.json", "limit.json"]
JOBS = {"transfer": "transfer.py", "audit": "audit.py", "recheck": "recheck.py",
        "fixaudio": "fixaudio.py", "stats": "stats.py", "report": "report.py",
        "reclip": "reclip.py", "recent": "recent.py", "facebook": "facebook.py", "rotate": "rotate.py"}


def unlock():
    for p in glob.glob(f"{V}/**/*.enc", recursive=True):
        out = p[len(V) + 1:-4]
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        open(out, "wb").write(F.decrypt(open(p, "rb").read()))


def lock(files):
    for f in files:
        if not os.path.exists(f):
            continue
        enc, data = f"{V}/{f}.enc", open(f, "rb").read()
        if os.path.exists(enc):
            try:
                if F.decrypt(open(enc, "rb").read()) == data:
                    continue
            except Exception:
                pass
        os.makedirs(os.path.dirname(enc), exist_ok=True)
        open(enc, "wb").write(F.encrypt(data))


def merge_and_push():
    """Save this run's data on top of whatever other runs saved meanwhile, merging instead of conflicting."""
    import json, subprocess
    mine = {f: json.load(open(f)) for f in DATA if os.path.exists(f)}
    extra = glob.glob("reports/*.md") + glob.glob("logs/*.log")
    for attempt in range(5):
        subprocess.run(["git", "fetch", "-q", "origin", "main"], check=True)
        subprocess.run(["git", "reset", "-q", "--hard", "origin/main"], check=True)
        for f, local in mine.items():
            enc = f"{V}/{f}.enc"
            remote = json.loads(F.decrypt(open(enc, "rb").read())) if os.path.exists(enc) else None
            if isinstance(local, dict) and isinstance(remote, dict):
                merged = {**remote, **local}
            elif f == "catalogue.json" and isinstance(remote, list):
                by_id = {c["id"]: c for c in remote}
                by_id.update({c["id"]: c for c in local})
                merged = list(by_id.values())
            else:
                merged = local
            json.dump(merged, open(f, "w"), indent=1, ensure_ascii=False)
        lock(list(mine) + extra)
        subprocess.run(["git", "add", V], check=True)
        if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode == 0:
            return
        subprocess.run(["git", "commit", "-q", "-m", "Progress update"], check=True)
        if subprocess.run(["git", "push", "-q", "origin", "HEAD:main"]).returncode == 0:
            return
    sys.exit("could not save progress")


mode = sys.argv[1] if len(sys.argv) > 1 else "transfer"
if mode == "lockcode":
    # New or updated code arrives as a readable .py file: encrypt it into the vault and remove the readable copy.
    import subprocess
    fresh = [f for f in glob.glob("*.py") if f != "run.py"]
    lock(fresh)
    for f in fresh:
        subprocess.run(["git", "rm", "-q", "--cached", "--ignore-unmatch", f], check=True)
        os.remove(f)
    subprocess.run(["git", "add", V], check=True)
    if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode != 0:
        subprocess.run(["git", "-c", "user.name=transfer-bot", "-c", "user.email=transfer-bot@users.noreply.github.com",
                        "commit", "-q", "-m", "Code update (encrypted)"], check=True)
        subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], check=True)
    print(f"Locked {len(fresh)} code file(s).")
    sys.exit(0)
if mode == "rekey":
    # Re-encrypt the whole vault with a new key (VAULT_KEY_NEW), then the old key can be retired.
    import subprocess
    N = Fernet(base64.urlsafe_b64encode(hashlib.sha256(os.environ["VAULT_KEY_NEW"].encode()).digest()))
    files = glob.glob(f"{V}/**/*.enc", recursive=True)
    for p in files:
        open(p, "wb").write(N.encrypt(F.decrypt(open(p, "rb").read())))
    open(".rekeyed", "w").write("1")
    subprocess.run(["git", "add", V], check=True)
    subprocess.run(["git", "-c", "user.name=transfer-bot", "-c", "user.email=transfer-bot@users.noreply.github.com",
                    "commit", "-q", "-m", "Code update (encrypted)"], check=True)
    subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], check=True)
    print(f"Re-keyed {len(files)} files.")
    sys.exit(0)
if mode == "save":
    if os.path.exists(".rekeyed"):
        sys.exit(0)
    merge_and_push()
    sys.exit(0)
unlock()
buf, code = io.StringIO(), 0
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    try:
        runpy.run_path(JOBS[mode], run_name="__main__")
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (1 if e.code else 0)
    except Exception:
        import traceback
        traceback.print_exc()
        code = 1
os.makedirs("logs", exist_ok=True)
open(f"logs/{mode}.log", "w").write(buf.getvalue())
lock(DATA + glob.glob("reports/*.md") + [f"logs/{mode}.log"])
print(f"{mode} finished ({'ok' if code == 0 else 'error'}) - details are in the encrypted log.")
sys.exit(code)
