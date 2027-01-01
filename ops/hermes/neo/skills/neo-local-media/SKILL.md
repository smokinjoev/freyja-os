---
name: neo-local-media
description: Generate images, speech, music, or sound using the existing private Vulcan local-media service, and display results inline in LibreChat or OpenWebUI. Use for draw/create/generate an image requests. Photo searches use the search MCP instead.
---
# Local media on Vulcan

The generator is already running locally; no subscription or cloud image API is required. Use the terminal tool to submit a request and save its binary response to the published output directory. Never print credentials or the config file. Do not claim generation is unavailable before trying this skill.

Run this with the requested prompt. Choose kind image, speech, music, or sound. Generation can take minutes; use terminal timeout 180 and process management to continue if it backgrounds.

```python
import urllib.request, json, uuid
from pathlib import Path
config = json.loads(Path("/root/.config/neo-media.json").read_text())
kind = "image"
prompt = "REPLACE WITH THE REQUESTED IMAGE DESCRIPTION"
request = urllib.request.Request(config["url"], data=json.dumps({"kind":kind,"prompt":prompt}).encode(), headers={"Authorization":"Bearer "+config["token"],"Content-Type":"application/json"})
with urllib.request.urlopen(request, timeout=900) as response:
    content = response.read()
filename = str(uuid.uuid4()) + (".png" if kind == "image" else ".wav")
output = Path("/published") / filename
output.write_bytes(content)
output.chmod(0o644)
print("/static/neo/" + filename)
```

After success, display `![brief description](RETURNED_URL)` in the final response. For audio provide a Markdown link. Never return only a filesystem path. Only claim success after the request and file write succeed. Report backend errors honestly.

For existing web photos, use the search MCP `searxng_web_search` with `categories="images"` and `result_detail="full"`. Read its schema with tool_describe. Select relevant results with real image URLs (img_src), and embed the requested number as `![descriptive caption](img_src)` with source-page links. Refine poor results. General vacation photo requests mean public example photos. Do not invent URLs or describe generated images as real photos.
