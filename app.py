import os
from flask import Flask, request, jsonify, render_template_string
from instagrapi import Client
from instagrapi.exceptions import (
    LoginRequired,
    MediaNotFound,
    ChallengeRequired,
    RateLimitError,
)

app = Flask(__name__)

PAGE = """
<!doctype html><meta charset="utf-8"><title>IG Comment Bot</title>
<style>body{font:15px system-ui;max-width:520px;margin:40px auto;padding:0 16px}
input,textarea{width:100%;padding:8px;margin:6px 0;box-sizing:border-box}
button{padding:10px 18px}pre{background:#111;color:#0f0;padding:12px;overflow:auto}</style>
<h2>Post a comment</h2>
<input id="url" placeholder="https://www.instagram.com/p/XXXXXXXXXXX/">
<textarea id="comment" rows="3" placeholder="Comment text"></textarea>
<input id="sid" placeholder="sessionid (optional if set in env)">
<button onclick="go()">Comment</button>
<pre id="out"></pre>
<script>
async function go(){
  const r = await fetch('/comment',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({url:url.value,comment:comment.value,sessionid:sid.value})});
  out.textContent = JSON.stringify(await r.json(), null, 2);
}
</script>
"""


def make_client(sessionid: str) -> Client:
    cl = Client()
    cl.login_by_sessionid(sessionid)   # reuses the cookie, no re-login
    return cl


@app.get("/")
def index():
    return render_template_string(PAGE)


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/comment")
def comment():
    data = request.get_json(force=True, silent=True) or {}
    url = (data.get("url") or "").strip()
    text = (data.get("comment") or "").strip()
    sessionid = (data.get("sessionid") or os.environ.get("IG_SESSIONID") or "").strip()

    if not (url and text and sessionid):
        return jsonify(ok=False, error="url, comment and sessionid are required"), 400

    try:
        cl = make_client(sessionid)

        # URL -> pk -> compound media id (what media_comment expects)
        try:
            media_pk = cl.media_pk_from_url(url)
        except ValueError:
            return jsonify(ok=False, error="Could not parse a media ID from that URL"), 400

        media_id = cl.media_id(media_pk)
        res = cl.media_comment(media_id, text)

        return jsonify(ok=True, media_pk=media_pk, comment_id=str(res.pk))

    except LoginRequired:
        return jsonify(ok=False, error="sessionid is invalid or expired"), 401
    except ChallengeRequired:
        return jsonify(
            ok=False,
            error="Instagram wants a challenge — confirm it in the app, then retry",
        ), 403
    except MediaNotFound:
        return jsonify(ok=False, error="Post not found or private"), 404
    except RateLimitError:
        return jsonify(ok=False, error="Rate limited — slow down and retry later"), 429
    except Exception as e:
        return jsonify(ok=False, error=str(e), type=type(e).__name__), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
