"""Address-to-address commute estimates using swisstopo, Transport API and OSRM.

Jordi Martinez, with coding assistance from ChatGPT (2026-11-30). Details in AI_LOG.csv.
"""
import csv
import re
from functools import lru_cache
from html import unescape
from math import isfinite

import requests
import streamlit as st

from real_data import BASE
from transport_pipeline import PT_API

HEADERS = {'User-Agent': 'WhereShouldILive/1.0 (https://github.com/nicolamorandini/Project_repo)'}


def get_json(url, params):
    """Perform an HTTP GET request with a project User-Agent and return parsed JSON."""
    response = requests.get(url, params=params, headers=HEADERS, timeout=(3, 10))
    response.raise_for_status()
    return response.json()


@st.cache_data(ttl=86400, max_entries=300, show_spinner=False)
def addresses(query):
    """Search Swiss street addresses via the swisstopo API and return (label, lat, lon) tuples."""
    result = get_json('https://api3.geo.admin.ch/rest/services/api/SearchServer',
                      dict(searchText=query, origins='address', type='locations', sr=4326, limit=6))
    matches = []
    for item in result['results']:
        attrs = item['attrs']
        # Strip HTML highlighting tags returned by swisstopo (e.g. <b>...</b>).
        label = unescape(re.sub('<[^>]+>', '', attrs['label']))
        match = (label, float(attrs['lat']), float(attrs['lon']))
        if match not in matches:
            matches.append(match)
    return matches


@lru_cache(maxsize=1)
def stop_zones():
    """Load the bundled ZVV stop-to-zone lookup table once into memory."""
    with (BASE / 'data/zvv_stop_zones.csv').open(encoding='utf-8') as source:
        return {stop_key(row['stop']): int(row['zone']) for row in csv.DictReader(source)}


def stop_key(name):
    """Normalize a ZVV stop name so timetable names match the official ZVV directory."""
    key = re.sub(r'\s*([,/])\s*', r'\1', name.strip().casefold())
    # Timetable and ZVV use different word orders for Zürich station stops.
    match = re.fullmatch(r'zürich ([^,]+),(?:bahnhof|bhf\.?)(/.*)?', key)
    if match:
        district, suffix = match.groups()
        if district == 'wollishofen' and suffix == '/staubst':
            return 'zürich,bhf. wollishofen/staubstr.'
        if not suffix:
            return f'zürich,bahnhof {district}'
    return key


def fare_level(sections):
    """Estimate the NetworkPass from zones of the published stops on transit legs."""
    zones = set()
    for section in sections:
        journey = section.get('journey')
        if not journey:
            if section.get('walk') is None:
                return None
            continue
        stops = journey.get('passList') or []
        if len(stops) < 2:
            return None
        for stop in stops:
            zone = stop_zones().get(stop_key(stop['station'].get('name') or ''))
            if zone is None:
                return None
            zones.add(zone)
    if not sections:
        return None
    if not zones:
        return 0  # Entire itinerary on foot
    # ZVV rules count Zürich city (110) and Winterthur (120) as two zones each; fares cap at level 6.
    return min(6, max(2, len(zones) + len(zones & {110, 120})))


@st.cache_data(ttl=3600, max_entries=2000, show_spinner=False)
def journey(origin, destination, mode, travel_date):
    """Compute one-way (minutes, km, zvv_fare_level) between two (lat, lon) coordinates."""
    if mode == 'Public transport':
        # Query transport.opendata.ch for a weekday 08:00 departure between coordinates.
        params = {'from': ','.join(map(str, origin)), 'to': ','.join(map(str, destination)),
                  'date': travel_date, 'time': '08:00', 'limit': 1}
        connections = get_json(f'{PT_API}/connections', params)['connections']
        if not connections:
            raise ValueError('No scheduled connection found.')
        trip = connections[0]
        minutes = (trip['to']['arrivalTimestamp'] - trip['from']['departureTimestamp']) / 60
        if minutes < 0:
            raise ValueError('Invalid timetable duration.')
        level = fare_level(trip['sections'])
        return minutes, None, level
    # Road routing via public OSRM server (OpenStreetMap); motorbike uses the car profile.
    profile = 'bike' if mode == 'Bike' else 'car'
    # OSRM expects coordinates in longitude,latitude order.
    points = ';'.join(f'{lon},{lat}' for lat, lon in (origin, destination))
    url = f'https://routing.openstreetmap.de/routed-{profile}/route/v1/driving/{points}'
    result = get_json(url, {'overview': 'false'})
    if result.get('code') != 'Ok' or not result.get('routes'):
        raise ValueError('No road route found.')
    route = result['routes'][0]
    minutes, km = route['duration'] / 60, route['distance'] / 1000
    if not all(isfinite(v) and v >= 0 for v in (minutes, km)):
        raise ValueError('Invalid road route.')
    return minutes, km, None
