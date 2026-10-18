import json, runpy, sys
from pathlib import Path
script = Path.cwd() / "checks/verify-browser.py"
def trace(frame, event, arg):
    if frame.f_code.co_name == "matches_snapshot" and event == "exception":
        loc = frame.f_locals
        page = loc.get("page")
        snapshot = loc.get("snapshot")
        diagnostic = {"error": repr(arg[1]), "expected_snapshot": snapshot, "current_relay": frame.f_back.f_locals.get("relay",{}).get("snapshot")}
        if page:
            diagnostic["actual_dom_frame"] = page.locator("#frame-id").inner_text()
            diagnostic["api_state"] = page.request.get("http://127.0.0.1:8013/api/state").json()
        Path(".runtime/fresh-evidence/snapshot-mismatch-diagnostic.json").write_text(json.dumps(diagnostic,indent=2)+"\n")
    return trace
sys.settrace(trace)
sys.argv=[str(script), "--base-url", "http://127.0.0.1:8013", "--output", str(Path.cwd()/"verification/fresh-diagnostic-screenshots")]
runpy.run_path(str(script),run_name="__main__")
