"""Pre-merge test against the real Spotify account.

Makes the same Spotify calls main.py makes, with the real credentials, but only
writes to one private playlist kept for testing, so "Top Tracks Per Month" and
the archive playlists are untouched:

1. refreshes the access token and reads your top 50 tracks (GET /me/top/tracks)
2. lists your playlists (GET /me/playlists) and reads "Top Tracks Per Month"
   (GET /playlists/{id}/items)
3. finds or creates the private test playlist (POST /me/playlists)
4. replaces its tracks the way main.py does, empty first and then the top
   tracks (PUT /playlists/{id}/items), and reads them back in order
5. adds tracks at the top the way main.py fills the archive
   (POST /playlists/{id}/items) and checks they landed first

Exits non-zero on any failure, so the GitHub check goes red.
"""
import logging
import sys

import spotipy

import main as app

logger = logging.getLogger("smoke_test")

TEST_PLAYLIST_NAME = "[Test] Top Tracks Monthly pre-merge check"


def all_playlists(sp):
    playlists, offset = [], 0
    while True:
        batch = sp.current_user_playlists(limit=50, offset=offset)["items"]
        if not batch:
            return playlists
        playlists.extend(batch)
        offset += 50


def playlist_uris(sp, playlist_id):
    # Same read main.py does: GET /playlists/{id}/items, 'item' key with 'track' fallback
    uris, offset = [], 0
    while True:
        items = sp.playlist_items(playlist_id, offset=offset, limit=50, additional_types=("track",))["items"]
        if not items:
            return uris
        for item in items:
            track = item.get("item") or item.get("track")
            if track and track.get("id"):
                uris.append("spotify:track:" + track["id"])
        offset += 50


def check(condition, message):
    if not condition:
        logger.error(f"FAILED: {message}")
        sys.exit(1)
    logger.info(f"ok: {message}")


def run():
    if not app.CLIENT_ID or not app.CLIENT_ID_SECRET or not app.REFRESH_ACCESS_TOKEN:
        check(False, "Spotify secrets are set")

    sp = spotipy.Spotify(auth=app.refresh_access_token(app.REFRESH_ACCESS_TOKEN))
    logger.info("ok: refreshed access token")

    top = list(dict.fromkeys(app.get_top50tracks_short(sp).values()))
    check(len(top) >= 2, f"read {len(top)} top tracks with GET /me/top/tracks")

    playlists = all_playlists(sp)
    check(len(playlists) > 0, f"listed {len(playlists)} playlists with GET /me/playlists")

    main_playlist = next((p for p in playlists if p["name"] == "Top Tracks Per Month"), None)
    if main_playlist:
        live = playlist_uris(sp, main_playlist["id"])
        check(len(live) > 0, f"read {len(live)} tracks from 'Top Tracks Per Month' with GET /playlists/{{id}}/items")
    else:
        logger.info("skip: 'Top Tracks Per Month' wasn't found, so there's no real playlist to read")

    test = next((p for p in playlists if p["name"] == TEST_PLAYLIST_NAME), None)
    if test:
        test_id = test["id"]
        logger.info("ok: reusing the private test playlist")
    else:
        test_id = sp.current_user_playlist_create(
            name=TEST_PLAYLIST_NAME,
            public=False,
            description="Used by the Top Tracks Monthly pre-merge test. Safe to delete.",
        )["id"]
        check(bool(test_id), "created the private test playlist with POST /me/playlists")

    split = max(1, min(len(top) // 2, 10))
    base, extra = top[split:split + 20], top[:split]

    sp.playlist_replace_items(test_id, [])
    check(playlist_uris(sp, test_id) == [], "emptied the test playlist with PUT /playlists/{id}/items")

    sp.playlist_replace_items(test_id, base)
    check(playlist_uris(sp, test_id) == base, f"replaced it with {len(base)} top tracks in order")

    sp._post(f"playlists/{test_id}/items", payload={"uris": extra, "position": 0})
    check(playlist_uris(sp, test_id) == extra + base, f"added {len(extra)} tracks at the top with POST /playlists/{{id}}/items")

    logger.info("All checks passed")


if __name__ == "__main__":
    run()
