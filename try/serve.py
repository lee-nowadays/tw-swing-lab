"""起真的後端；BREAK=1 時 /api/overnight-vote 會壞掉（500）。"""
import os, sys, uvicorn
from twswing.web import api
if os.environ.get("BREAK"):
    real = api.overnight.view
    def boom(e, *a):
        if a: raise RuntimeError("故意弄壞")
        return real(e)
    api.overnight.view = boom
uvicorn.run(api.app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
