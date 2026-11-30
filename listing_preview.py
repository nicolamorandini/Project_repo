"""Public Flatfox listing metadata for the map card. Generated with ChatGPT, 2026-11-30."""
from urllib.parse import urljoin

import requests
import streamlit as st


@st.cache_data(ttl=900, max_entries=1600, show_spinner=False)
def fetch_listing_preview(listing_id):
    """Fetch only the selected listing. Flatfox can withdraw a listing or omit its street."""
    try:
        response = requests.get(
            f'https://flatfox.ch/api/v1/public-listing/{int(listing_id)}/',
            params={'expand': 'cover_image'}, timeout=(2, 4))
        response.raise_for_status()
        listing = response.json()
    except (requests.RequestException, ValueError):
        return None
    if not isinstance(listing, dict) or listing.get('pk') != listing_id:
        return None
    cover = listing.get('cover_image')
    photo = None
    if isinstance(cover, dict):
        for field in ('url_listing_search', 'url_thumb_m', 'url'):
            path = cover.get(field)
            if isinstance(path, str) and path.strip():
                # Flatfox also serves signed thumbnails relative to its own domain.
                url = urljoin('https://flatfox.ch/', path.strip())
                if url.startswith(('https://', 'http://')):
                    photo = url
                    break
    return {'address': listing.get('public_address'), 'photo': photo}
