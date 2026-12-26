import logging
import os
import re

import requests
from flask import Flask, jsonify, render_template_string, request

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("igbot")

app = Flask(__name__)

IG_APP_ID = "936619743392459"
IG_ASBD_ID = "129477"
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

BASE_HEADERS = {
    "User-Agent": UA,
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "X-IG-App-ID": IG_APP_ID,
    "X-ASBD-ID": IG_ASBD_ID,
    "X-Instagram-AJAX": "1",
    "X-Requested-With": "XMLHttpRequest",
    "Origin": "https://www.instagram.com",
    "Referer": "https://www.instagram.com/",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Dest": "empty",
}


class BotError(Exception):
    def __init__(self, msg, code=400, detail=None):
        super().__init__(msg)
        self.msg, self.code, self.detail = msg, code, detail


def shortcode_to_media_id(shortcode: str) -> str:
    n = 0
    for ch in shortcode:
        n = n * 64 + ALPHABET.index(ch)
    return str(n)


def parse_shortcode(url: str):
    m = re.search(r"instagram\.com/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", url)
    return m.group(1) if m else None


def make_session(sessionid: str) -> requests.Session:
    s = requests.Session()
    s.headers.update(BASE_HEADERS)
    s.cookies.set("sessionid", sessionid, domain=".instagram.com")
    return s


def prime(s: requests.Session) -> str:
    """Load the homepage once to get a csrftoken cookie + verify the session."""
    r = s.get("https://www.instagram.com/", timeout=30)
    if r.status_code != 200:
        raise BotError(f"homepage returned {r.status_code}", 502)

    if '"viewer":null' in r.text or "checkpoint" in r.url:
        raise BotError("sessionid expired or checkpoint required", 401)

    csrf = s.cookies.get_dict().get("csrftoken")
    if not csrf:
        m = re.search(r'"csrf_token":"([^"]+)"', r.text)
        csrf = m.group(1) if m else None
    if not csrf:
        raise BotError("could not obtain csrftoken", 502, r.text[:300])
    return csrf


def resolve_media_id(s: requests.Session, url: str) -> tuple:
    sc = parse_shortcode(url)
    if sc:
        return shortcode_to_media_id(sc), "shortcode"

    m = re.search(r"instagram\.com/stories/[^/]+/(\d+)", url)
    if m:
        return m.group(1), "story"

    r = s.get(url, timeout=30)
    m = re.search(r'"media_id":"(\d+)"', r.text) or re.search(r'"pk":(\d+)', r.text)
    if m:
        return m.group(1), "scrape"
    raise BotError("could not resolve media id from URL", 422)


def post_comment(sessionid: str, url: str, text: str) -> dict:
    s = make_session(sessionid)
    csrf = prime(s)
    media_id, method = resolve_media_id(s, url)

    r = s.post(
        f"https://www.instagram.com/api/v1/web/comments/{media_id}/add/",
        data={"comment_text": text, "is_carousel_comment": "true"},
        headers={
            "X-CSRFToken": csrf,
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": url,
        },
        timeout=30,
    )

    try:
        data = r.json()
    except ValueError:
        data = {"raw": r.text[:400]}

    if r.status_code == 429:
        raise BotError(
            "rate limited by Instagram", 429,
            {"retry_after": r.headers.get("Retry-After", "unknown")},
        )
    if r.status_code == 401:
        raise BotError("unauthorized — bad sessionid", 401, data)
    if data.get("message") == "checkpoint_required":
        raise BotError("checkpoint_required — open the app and verify the login", 403, data)
    if data.get("message") == "feedback_required":
        raise BotError("feedback_required — comment blocked, wait a few minutes", 429, data)
    if r.status_code != 200 or (data.get("status") not in (None, "ok")):
        raise BotError(f"instagram rejected the comment ({r.status_code})", 502, data)

    comment = data.get("comment") or {}
    return {
        "ok": True,
        "media_id": media_id,
        "resolved_via": method,
        "comment_id": comment.get("pk"),
        "comment_text": comment.get("text", text),
    }


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/api/comment")
def api_comment():
    payload = request.get_json(silent=True) or request.form.to_dict() or request.args.to_dict()
    sessionid = (payload.get("sessionid") or os.environ.get("IG_SESSIONID") or "").strip()
    url = (payload.get("url") or "").strip()
    text = (payload.get("text") or "").strip()

    if not sessionid:
        return jsonify(ok=False, error="missing sessionid"), 400
    if not url or "instagram.com" not in url:
        return jsonify(ok=False, error="missing or invalid post url"), 400
    if not text:
        return jsonify(ok=False, error="empty comment"), 400

    log.info("commenting on %s (%d chars)", url, len(text))
    try:
        return jsonify(post_comment(sessionid, url, text))
    except BotError as e:
        return jsonify(ok=False, error=e.msg, detail=e.detail), e.code
    except requests.RequestException as e:
        return jsonify(ok=False, error=f"network error: {e}"), 502


@app.get("/")
def index():
    return render_template_string(PAGE)


PAGE = """<!doctype html>
<meta charset="utf-8"><title>IG Comment Bot</title>
<style>
 body{font:15px/1.5 system-ui;max-width:620px;margin:40px auto;padding:0 16px}
 input,textarea{width:100%;padding:9px;margin:6px 0;border:1px solid #ccc;border-radius:6px;box-sizing:border-box}
 button{padding:10px 18px;border:0;border-radius:6px;background:#111;color:#fff;cursor:pointer}
 pre{background:#f4f4f4;padding:12px;border-radius:6px;white-space:pre-wrap;word-break:break-all}
</style>
<h2>Instagram Comment Bot</h2>
<p>Paste your own <code>sessionid</code> cookie. Nothing is stored server-side.</p>
<form id="f">
  <input name="url" placeholder="https://www.instagram.com/p/XXXXXXXXXXX/" required>
  <input name="sessionid" placeholder="sessionid cookie value" required>
  <textarea name="text" rows="3" placeholder="your comment" required></textarea>
  <button>Send comment</button>
</form>
<pre id="out">—</pre>
<script>
document.getElementById('f').onsubmit = async (e) => {
  e.preventDefault();
  const body = Object.fromEntries(new FormData(e.target));
  const out = document.getElementById('out');
  out.textContent = 'working…';
  const r = await fetch('/api/comment', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body)
  });
  out.textContent = JSON.stringify(await r.json(), null, 2);
};
</script>
"""
COMMENT_ENDPOINTS = (
    "https://www.instagram.com/api/v1/media/{mid}/comment/",
    "https://www.instagram.com/api/v1/web/comments/{mid}/add/",
)


def _is_html(resp) -> bool:
    ct = resp.headers.get("Content-Type", "")
    return "text/html" in ct or resp.text.lstrip().startswith("<!DOCTYPE")


def _check(r, data, media_id, method, text, endpoint):
    if r.status_code == 429:
        raise BotError("rate limited by Instagram", 429,
                       {"retry_after": r.headers.get("Retry-After", "unknown")})
    if r.status_code == 401:
        raise BotError("unauthorized — bad sessionid", 401, data)
    if data.get("message") == "checkpoint_required":
        raise BotError("checkpoint_required — open the app and verify", 403, data)
    if data.get("message") == "feedback_required":
        raise BotError("feedback_required — comment blocked, wait a few minutes", 429, data)
    if r.status_code != 200 or data.get("status") not in (None, "ok"):
        raise BotError(f"instagram rejected the comment ({r.status_code})", 502,
                       {"media_id": media_id, "endpoint": endpoint, **data})

    c = data.get("comment") or {}
    return {"ok": True, "media_id": media_id, "resolved_via": method,
            "endpoint": endpoint, "comment_id": c.get("pk"),
            "comment_text": c.get("text", text)}


def post_comment(sessionid: str, url: str, text: str) -> dict:
    s = make_session(sessionid)
    csrf = prime(s)
    media_id, method = resolve_media_id(s, url)
    log.info("resolved media_id=%s via %s", media_id, method)

    last = None
    for tmpl in COMMENT_ENDPOINTS:
        endpoint = tmpl.format(mid=media_id)
        r = s.post(
            endpoint,
            data={"comment_text": text},
            headers={
                "X-CSRFToken": csrf,
                "X-IG-App-ID": IG_APP_ID,
                "Content-Type": "application/x-www-form-urlencoded",
                "Referer": url,
            },
            timeout=30,
        )
        try:
            data = r.json()
        except ValueError:
            data = {"raw": r.text[:200]}

        if r.status_code == 404 and _is_html(r):
            log.warning("HTML 404 on %s — falling through", endpoint)
            last = (endpoint, r, data)
            continue
        return _check(r, data, media_id, method, text, endpoint)

    endpoint, r, data = last
    raise BotError(
        f"every comment endpoint returned 404 (media_id={media_id}, resolved via {method})",
        502,
        {"media_id": media_id, "endpoint": endpoint, "raw": data.get("raw")},
    )
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
