#!/usr/bin/env python3
"""Ctrl+Alt+U: alterna surdo sem prazo / voltar a ouvir (toggle)."""
import json, urllib.request
API = "http://127.0.0.1:8000"
body = json.dumps({"toggle": True}).encode()
req = urllib.request.Request(API + "/v1/ultron/voice/mute", data=body,
    headers={"Content-Type": "application/json"}, method="POST")
print(urllib.request.urlopen(req, timeout=3).read().decode())
