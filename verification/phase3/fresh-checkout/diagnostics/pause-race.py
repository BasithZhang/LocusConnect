import json, shutil, time
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
base="http://127.0.0.1:8013"
relay={"snapshot":None}
rows=[]
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path=shutil.which("chromium"),headless=True,args=["--no-sandbox","--disable-dev-shm-usage"])
 context=browser.new_context(viewport={"width":1440,"height":1000})
 def route(client):
  server=client.connect_to_server()
  def receive(raw):
   state=json.loads(raw)
   if state.get("type")=="state": relay["snapshot"]=state
   client.send(raw)
  server.on_message(receive)
 context.route_web_socket("**/ws",route)
 page=context.new_page(); page.goto(base,wait_until="networkidle")
 expect(page.locator("#fog-status")).to_have_text("Connected")
 for i in range(24):
  page.locator("#reset-button").click(); page.locator("#start-button").click()
  page.wait_for_function("Number(document.querySelector('#frame-id').textContent)>=1")
  page.wait_for_timeout(320+(i%8)*20)
  page.locator("#pause-button").click()
  expect(page.locator("#playback-state")).to_have_text("Paused")
  state=page.request.get(base+"/api/state").json()
  expected=relay["snapshot"]
  actual=page.locator("#frame-id").inner_text()
  row={"iteration":i,"relay_frame":expected["frame_id"],"relay_revision":expected["revision"],"relay_playback":expected["playback"],"api_frame":state["frame_id"],"api_revision":state["revision"],"api_playback":state["playback"],"dom_frame":actual}
  rows.append(row)
  if actual != str(expected["frame_id"]):
   print("CONFIRMED",json.dumps(row),flush=True); break
 else: print("NO_MISMATCH",flush=True)
 page.request.post(base+"/api/control",data={"action":"reset"})
 browser.close()
Path(".runtime/fresh-evidence/pause-race-diagnostic.json").write_text(json.dumps(rows,indent=2)+"\n")
