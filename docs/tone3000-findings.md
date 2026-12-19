# TONE3000 in the browser (issue 7): findings

Issue 7 asks for picking and auditioning TONE3000 captures on the unit, without download → convert → upload by hand.

## The API (read 2026-12-19, https://www.tone3000.com/api, "version 1, may change")

- OAuth 2.0 with PKCE. A static page can do it: the publishable key (`t3k_pub_…`, the client_id) is meant for browser
  code; the secret key (`t3k_cs_…`) must never go in a page or in git. Tokens last 3600 s, with a refresh token.
- **Select flow** (`prompt=select_tone`): TONE3000's own sign-in and tone browser (`format=nam`, `architecture=2`,
  `preview=true` for demo players, `menubar=true`), then back to the page with `code` and `tone_id`.
- `GET /tones/{id}`, `GET /models?tone_id=…&architecture=2` (each model has `model_url`, `size`, `name`), then
  `model_url` fetched with the Bearer token. 100 requests a minute.
- Terms: free for independent integrations that follow the Design Requirements (a partnership splash before sign-in,
  the tone's image, title, gear type, format and creator wherever a tone shows, a "Browse TONE3000" path, the
  TONE3000 logo first, then the T3K mark) and cross-promote (logo and link to tone3000.com on the site). No sign-off
  needed for independent integrations. Search is heavily rate-limited: use Select instead.
- Nothing from TONE3000 goes into git: captures go from TONE3000 to the user's browser and unit at run time.

## Test (2026-12-19, `tools/tone3000/test.html`, local only, not committed)

Served from the repo root on localhost:8767; the user signed in and picked tone 124356 (Fender Tweed Bassman 5F6A 1957
Edge of Breakup, @amalgamaudio, amp-cab, licence t3k).

| Step | Result |
|---|---|
| token exchange, POST /oauth/token | 200 (CORS fine) |
| GET /tones/124356 | 200 |
| GET /models?tone_id=… | 200, 1 model, `size: null` |
| download `model_url` with the token | 200 (CORS fine), 288 KB |
| `NAM2IR.convert` | converts: an A2 slimmable file, its Lite part taken |

So the whole TONE3000 side works from a static page, and A2 files (slimmable) carry the Lite submodel the unit runs.
`size` is null for A2 slimmable models, so the page can't filter on it: try the converter instead.

## The unit side: a slot rewritten while NAM plays it (tested 2026-12-19)

Slot 21 (empty before) ← `captures/5150_head.wav` ("T3K test A"); the user played a spare preset with NAM A2 Lite on
Model 21; then slot 21 ← `captures/orange_head.wav` ("T3K test B") over USB (tools/ir_upload.py put, about 1 s, read
back exactly) **while it played. The sound changed to the Orange at once, with no crash or lock-up**, so NAM re-reads
its slot when the slot is written. No knob nudge is needed. Auditioning can use one scratch slot.

The Orange came through much quieter: most likely just the two demo files' own levels (they're from the first
commit, made before level matching; their .nam sources aren't in the repo to check). The audition path would
convert with `match: true` (the setup page's level match, −18 dB), so captures arrive at a similar level.

Not tried yet: deleting a slot while a NAM block plays it. Clean-up went the safe way: the user left and deleted the
test preset, then slot 21 was cleared (2026-12-19); slots 19-21 are empty again.

## The audition page (2026-12-19, `tools/audition/index.html`, local, not committed)

A separate page (the user's choice, over a button in the preset builder): TONE3000 splash, sign-in by the Select
flow, Favorites / Downloaded / Created / Trending / Latest (NAM only), a tone's details and captures, **Audition**
(download, convert with `match: true`, write the audition slot, 21 by default, asking first if the slot holds
something the page didn't write) and **Keep** (copy to a slot of your choice). USB through web/flasher.js, one session
per action. The user tried it in Chrome with the unit: **it worked**. Afterwards slot 21 held the last audition
("Orange_Dual_Dark_100_CHA_V9_G3_T5_M5_B5_Preamp").

Ready for the site (2026-12-19): the publishable key in `CLIENT_ID`, the page in tools/deploy_pages.sh as `audition/`,
links from the other three pages, a README paragraph and a Thanks line linking tone3000.com. **Logo: text only, the
user's decision** (TONE3000's logo files are TONE3000 content, kept out of git; their site has no logo file to link
to). tools/tone3000/test.html stays local, uncommitted.

