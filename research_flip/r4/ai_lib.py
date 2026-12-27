"""第四輪：做題目。規則見 SPEC4.md。log 不印代號、日期對照或報酬。"""
import json, os, subprocess, sys
import numpy as np, pandas as pd

ROOT = sys.argv[2]
LET = "ABCDEFGHIJ"


def seal(obj, path):
    """用 pub.pem 加密（只有做題目的人解得開；裡面沒有答案）。"""
    t = os.environ["RUNNER_TEMP"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    k = os.urandom(32).hex()
    open(t + "/k", "w").write(k)
    open(t + "/p", "w").write(json.dumps(obj, ensure_ascii=False))
    subprocess.run(["gzip", "-9f", t + "/p"], check=True)
    subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-in", t + "/p.gz", "-out", t + "/c", "-pass", "file:" + t + "/k"], check=True)
    subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", ROOT + "/research_flip/r4/pub.pem", "-pkeyopt", "rsa_padding_mode:oaep", "-in", t + "/k", "-out", t + "/e"], check=True)
    import base64
    b = lambda f: base64.b64encode(open(f, "rb").read()).decode()  # noqa: E731
    json.dump({"key": b(t + "/e"), "data": b(t + "/c")}, open(path, "w"))
    for f in ("k", "p.gz"):
        os.remove(t + "/" + f)


def pc(x, n=1):
    return "–" if x is None or not np.isfinite(x) else f"{100*float(x):+.{n}f}".replace("+0.0", "0.0").replace("-0.0", "0.0") if n == 1 else f"{100*float(x):+.{n}f}"
