import base64, contextlib, glob, hashlib, io, os, runpy, sys
from cryptography.fernet import Fernet

seed = os.environ["VAULT_KEY"]
F = Fernet(base64.urlsafe_b64encode(hashlib.sha256(seed.encode()).digest()))
V = "vault"
DATA = ["catalogue.json", "uploaded.json", "pinned.json", "audit.json", "stats_snapshot.json", "shorts.json"]
JOBS = {"transfer": "transfer.py", "audit": "audit.py", "recheck": "recheck.py",
        "fixaudio": "fixaudio.py", "stats": "stats.py", "report": "report.py",
        "reclip": "reclip.py"}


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


mode = sys.argv[1] if len(sys.argv) > 1 else "transfer"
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
