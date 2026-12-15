import requests
import spotipy
from spotipy.oauth2 import SpotifyOAuth
import base64
from dotenv import load_dotenv
import os
import logging
from datetime import datetime, timezone

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

load_dotenv()

CLIENT_ID= os.getenv('client_id')
CLIENT_ID_SECRET = os.getenv('client_secret')
REFRESH_ACCESS_TOKEN = os.getenv('refresh_access_token')

def get_top50tracks_short(sp):
    top50playlist_short = {}
    try:
        results = sp.current_user_top_tracks(limit=50, offset=0, time_range='short_term')
        for idx, item in enumerate(results['items']):
           top50playlist_short[item['name']]=item['uri']

    except Exception as e:
        logger.error(f"An error occurred fetching top tracks: {e}")
        raise

    return top50playlist_short

# Function to refresh access token
def refresh_access_token(refresh_token):
    
    payload = {
        'grant_type': 'refresh_token',
        'refresh_token': refresh_token,
    }
    auth_header = {'Authorization': 'Basic ' + base64.b64encode((f'{CLIENT_ID}' + ':' + f'{CLIENT_ID_SECRET}').encode()).decode()}
    response = requests.post('https://accounts.spotify.com/api/token', data=payload, headers=auth_header)
    
    if response.status_code != 200:
        logger.error(f"Error refreshing token: {response.text}")
        response.raise_for_status()
        
    return response.json().get('access_token')

def main():

    logger.info("Script started")
    
    if not CLIENT_ID or not CLIENT_ID_SECRET or not REFRESH_ACCESS_TOKEN:
        raise ValueError("Spotify credentials not set. Please check Github Secrets.")

    new_access_token = refresh_access_token(f'{REFRESH_ACCESS_TOKEN}')

    sp = spotipy.Spotify(auth=new_access_token)
        
    top50playlist_short = get_top50tracks_short(sp)

    # Use UTC to match GitHub Actions runner timezone, avoiding month boundary mismatches
    current_date = datetime.now(timezone.utc)
    month_year = current_date.strftime("%B %Y")

    playlist_name = 'Top Tracks Per Month'
    archive_playlist_name = f'Top Tracks Archive {month_year}'

    playlists = []
    offset = 0

    while True:
        batch = sp.current_user_playlists(limit=50, offset=offset)["items"]
        if not batch:
            break
        playlists.extend(batch)
        offset += 50

    # Find the main rolling playlist
    playlist_id = None
    for playlist in playlists:
        if playlist["name"] == playlist_name:
            playlist_id = playlist["id"]
            break

    if playlist_id is None:
        raise ValueError(f"Main playlist '{playlist_name}' not found. Please create it manually first.")

    # Find archive playlist - collect ALL matches to detect accidental duplicates
    archive_matches = [p for p in playlists if p["name"] == archive_playlist_name]

    if len(archive_matches) > 1:
        logger.warning(f"Found {len(archive_matches)} duplicate playlists named '{archive_playlist_name}'. Using the first one.")

    archive_playlist_exists = len(archive_matches) > 0
    archive_playlist_id = archive_matches[0]["id"] if archive_playlist_exists else None

    if not archive_playlist_exists:
        new_playlist = sp.current_user_playlist_create(
            name=archive_playlist_name,
            public=True,
            description=f"Auto-generated archive of Top Tracks Per Month for {month_year}"
        )
        archive_playlist_id = new_playlist["id"]
        logger.info(f"Created new playlist: {archive_playlist_name}")
    else:
        logger.info(f"Playlist already exists: {archive_playlist_name}")

    archive_tracks = []
    offset = 0

    # GET /playlists/{id}/items (replaces the removed /playlists/{id}/tracks)
    while True:
        response = sp.playlist_items(archive_playlist_id, offset=offset, limit=50, additional_types=('track',))
        items = response['items']
        if not items:
            break
        for item in items:
            # Spotify renamed the per-entry 'track' key to 'item' (Feb 2026); 'track' is deprecated
            track = item.get('item') or item.get('track')
            if track and track.get('id'):
                archive_tracks.append(track['id'])
        offset += 50

    for i in range(len(archive_tracks)):
        archive_tracks[i] = 'spotify:track:'+ archive_tracks[i]

    new_archive_tracks = []

    for i in range(len(list(top50playlist_short.values()))):
        if list(top50playlist_short.values())[i] not in archive_tracks:
            new_archive_tracks.append(list(top50playlist_short.values())[i])

    # PUT /playlists/{id}/items (replaces the removed /playlists/{id}/tracks)
    sp.playlist_replace_items(playlist_id, list())
    sp.playlist_replace_items(playlist_id, list(top50playlist_short.values()))
    logger.info(f"Updated the playlist: {playlist_name}")

    if len(new_archive_tracks) > 0:
        # POST /playlists/{id}/items (replaces the removed /playlists/{id}/tracks)
        sp._post(f"playlists/{archive_playlist_id}/items", payload={"uris": new_archive_tracks, "position": 0})
        logger.info(f"Added {len(new_archive_tracks)} new tracks to the playlist: {archive_playlist_name}")
    else:
        logger.info("No new tracks to add to the archive playlist.")

    logger.info('Script Executed Successfully')

if __name__ == '__main__':
    main()

