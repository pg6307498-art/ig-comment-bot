# IG Comment Bot

POST a post URL + your own `sessionid` + text → bot comments via the private web API.

## Endpoints
- `GET  /health`
- `POST /api/comment  {url, sessionid, text}`
- `GET  /` — minimal form UI

## Local run
pip install -r requirements.txt
python app.py            # http://localhost:5000

## Deploy
Render reads render.yaml. Set IG_SESSIONID as a secret env var (optional — you can pass sessionid per request instead).
