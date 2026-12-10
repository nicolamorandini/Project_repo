"""Streamlit app: compare real Flatfox listings, ML fair-rent estimates and commuting costs.

Developed by the team with coding assistance from ChatGPT (2026-11-16, 2026-11-28, 2026-11-29, 2026-11-30)
and Claude (2026-12-01, 2026-12-08, 2026-12-10). Details per change in AI_LOG.csv.
"""
import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st
from requests import RequestException
from car_fuel import car_energy_rate
from workplace import addresses, journey
from transport_pipeline import next_tuesday
from listing_preview import fetch_listing_preview
from real_data import (load_listings, predict_rents, load_transport, valid_pass_prices,
                       estimate_zurich_pt_minutes, ZURICH_HB)
from costs import calculate_monthly_cost, calculate_ranking_score, salary_to_hourly_value
from transport_modes import calculate_transport_cost

st.set_page_config(page_title='Where Should I Live?', layout='wide')
st.title('Where Should I Live?')

@st.cache_data
def listing_data():
    """Load the repository snapshot and compute gross monthly rent predictions."""
    return predict_rents(load_listings())


# Flatfox place names that belong to a town in the route table.
PLACE_ALIASES = {'zurich': 'zürich', 'zürich-seebach': 'zürich', 'wipkingen, zurich': 'zürich',
                 'glattpark (opfikon)': 'opfikon', 'glattpark opfikon': 'opfikon',
                 'regensdorf / watt': 'regensdorf'}


@st.cache_data(ttl=3600, show_spinner=False)
def road_route_to_hb(lat, lon, mode):
    """One-way road route from an apartment to Zürich HB: (minutes, km). Motorbike uses the car profile."""
    minutes, km, _ = journey((lat, lon), ZURICH_HB, mode, None)
    return minutes, km


def municipality_key(names):
    """Normalize spelling for lookup against the team's route table."""
    key = (names.str.strip().str.casefold().str.replace(r'\s+zh$', '', regex=True)
           .str.replace('–', '-', regex=False).str.replace('zuerich', 'zürich', regex=False))
    return key.replace(PLACE_ALIASES)


def select_map_pin():
    """Use the picked listing ID across reruns, even when ranking order changes."""
    picked = st.session_state.apartment_map.selection.objects.get('apartments', [])
    if picked:
        st.session_state.pin_id = picked[0]['id']
        st.session_state.apartment_choice = picked[0]['id']
    else:
        st.session_state.pop('pin_id', None)


def clear_pin():
    """Remove the currently selected map pin so the selector shows all filtered flats."""
    st.session_state.pop('pin_id', None)


# Column names shown in the apartment tables (None = hide the column)
money = st.column_config.NumberColumn
RANKING_COLUMNS = {
    'id': None,
    'travel_date': None,
    'municipality': 'Municipality',
    'rooms': 'Rooms',
    'surface_m2': 'Area (m²)',
    'rent_gross': money('Rent (CHF)', format='%.0f'),
    'fair_rent': money('Fair rent (CHF)', format='%.0f'),
    'verdict': 'Verdict',
    'pt_minutes': money('Travel time (min)', format='%.0f'),
    'transport_monthly': money('Transport (CHF)', format='%.0f'),
    'cash_cost_monthly': money('Rent + transport (CHF)', format='%.0f'),
    'time_cost_monthly': money('Time value (CHF)', format='%.0f'),
    'total_cost_monthly': money('Total (CHF)', format='%.0f'),
    'score': money('Score', format='%.0f'),
    'time_source': 'Travel time from',
    'url': st.column_config.LinkColumn('Listing', display_text='Open on Flatfox'),
}
TOWN_COLUMNS = {
    'Gross rent (CHF)': money(format='%.0f'),
    'Rent + transport (CHF)': money(format='%.0f'),
    'Total including time (CHF)': money(format='%.0f'),
    'Fair-rent score': money(format='%.0f'),
}


# --- 1. Load real listings and ML fair-rent predictions ---
try:
    listings, metadata = listing_data()
except Exception as error:
    st.error(f'Cannot load the real listings/model: {error}')
    st.info('Use Python 3.12 and install requirements.txt. No fictional fallback is used.')
    st.stop()

# --- 2. Sidebar: user preferences, workplace destination and listing filters ---
st.sidebar.header('Your preferences')
# Optional custom Swiss workplace address (blank = default Zürich HB comparison).
address = st.sidebar.text_input('Workplace address (optional)', placeholder='Street, number and Swiss town',
                                help='Leave empty to use the Zürich HB station estimates.').strip()
destination = None
if address:
    try:
        matches = addresses(address)
    except (RequestException, ValueError, KeyError):
        st.error('Swiss address search is unavailable. Please retry.')
        st.stop()
    if not matches:
        st.info('No workplace address found. Include the street, house number and Swiss town.')
        st.stop()
    destination = st.sidebar.selectbox('Matched workplace', matches, format_func=lambda item: item[0])
destination_name = destination[0] if destination else 'Zürich HB'
st.caption(f'Compare real Flatfox asking rents and monthly commuting costs to {destination_name}.')
# Convert salary and working hours into an hourly opportunity cost for commuting time.
salary = st.sidebar.number_input('Annual salary including 13th salary (CHF)', min_value=0.0, value=85000.0, step=5000.0)
weekly_hours = st.sidebar.number_input('Weekly working hours', min_value=1.0, value=40.0, step=1.0)
fraction = st.sidebar.slider('Fraction of hourly pay assigned to travel time', 0.0, 1.0, 1.0, 0.1)
days = st.sidebar.number_input('Office days per month', min_value=0, max_value=31, value=20)
hourly = salary_to_hourly_value(salary, weekly_hours, fraction)
st.sidebar.caption(f'Time value: CHF {hourly:.2f}/hour. Enter your salary to include time costs.')
# Apartment search criteria (budget, room count) and transport mode selection.
budget = st.sidebar.number_input('Maximum gross monthly rent (CHF)', min_value=0.0, value=float(listings.rent_gross.max()), step=100.0)
rooms = st.sidebar.number_input('Rooms (0 = any)', min_value=0.0, value=0.0, step=0.5)
room_match = st.sidebar.radio('Room preference', ['At least', 'Exactly'], horizontal=True)
mode = st.sidebar.selectbox('Transport mode', ['Public transport', 'Bike', 'Motorbike', 'Car'])
fare_class, annual = 2, False
if mode == 'Public transport':
    fare_class = st.sidebar.selectbox('Public transport class', [2, 1])
    annual = st.sidebar.checkbox('Use annual pass price divided by 12')
    sort_columns = {'Fair-rent score': 'score', 'Total including time': 'total_cost_monthly',
                    'Rent + transport': 'cash_cost_monthly'}
    rank_by = st.sidebar.selectbox('Rank by', list(sort_columns))
p = st.sidebar.slider('Fair-rent ranking weight p', 0.0, 1.0, 0.5, 0.1,
                      help='How much the ML model counts in the "Fair-rent score" ranking. '
                           '0 = ignore the model; higher = move apartments the model sees as underpriced up.')
# Load station-to-HB transport snapshot and align Flatfox place names to canonical towns.
if not destination:
    try:
        transport = load_transport(fare_class=fare_class, annual=annual)
    except Exception as error:
        st.error(f'Transport data cannot be read: {error}')
        st.stop()
    route_names = transport.set_index(municipality_key(transport.municipality)).municipality
    canonical = municipality_key(listings.municipality).map(route_names)
    listings = listings.assign(municipality=canonical.fillna(listings.municipality))
# Apply municipality, rent budget and room filters before map and ranking calculations.
municipalities = st.sidebar.multiselect('Municipalities (empty = all)', sorted(listings.municipality.unique()))
room_filter = listings.rooms.eq(rooms) if room_match == 'Exactly' else listings.rooms.ge(rooms)
filtered = listings[(listings.rent_gross <= budget) & room_filter].copy()
if municipalities:
    filtered = filtered[filtered.municipality.isin(municipalities)]
if filtered.empty:
    st.info('No listings match these filters.')
    st.stop()

st.caption(f'{len(filtered)} matching listings. Asking rents are snapshots; check availability on Flatfox.')
st.info(f'Fair rent is a model estimate. Held-out mean absolute error: CHF {metadata["mae"]:.0f}/month. '
        'Some displayed listings were used to train the model, so their estimates are not independent valuations.')
def bars(data, label, value):
    """Horizontal bar chart starting at 0. Not zoomable, so scrolling the page cannot hide bars."""
    chart = alt.Chart(data).mark_bar().encode(
        x=alt.X(value, type='quantitative', scale=alt.Scale(zero=True)),
        y=alt.Y(label, type='nominal', sort=None, title=None))
    st.altair_chart(chart, width='stretch')


# Explain the machine learning part: what the model uses and how good it is.
FEATURE_NAMES = {'surface_m2': 'Living area', 'lon': 'Location (east-west)', 'lat': 'Location (north-south)',
                 'year_built': 'Year built', 'rooms': 'Rooms', 'year_missing': 'Year built unknown'}
with st.expander('How the fair-rent model works'):
    st.write('A Random Forest, trained on our Flatfox listings, predicts the rent per m² from the living area, '
             'rooms, year built and location. Multiplied by the area, this gives the "fair rent". '
             'If an asking rent is more than the model error below the fair rent, we call it underpriced; '
             'more than the error above, overpriced.')
    m1, m2 = st.columns(2)
    m1.metric('Model error (MAE)', f'CHF {metadata["mae"]:.0f}/month')
    m2.metric('Baseline error (town average per m²)', f'CHF {metadata["baseline_mae"]:.0f}/month')
    importance = metadata['importance'].rename(index=FEATURE_NAMES)
    st.caption('What the model relies on most (feature importance):')
    bars(importance.rename('Importance').rename_axis('Feature').reset_index(), 'Feature', 'Importance')
# --- 3. Join commuting routes (custom workplace API vs. Zürich HB database) ---
route_scope = 'HB'
if destination:
    # Reset cached workplace routes whenever destination, mode or timetable date changes.
    travel_date = next_tuesday()
    route_scope = f'{destination[1:]}/{mode}/{travel_date}'
    if st.session_state.get('route_scope') != route_scope:
        st.session_state.route_scope = route_scope
        st.session_state.workplace_routes = {}
    routes = st.session_state.workplace_routes
    selected = st.session_state.get('apartment_choice')
    by_id = filtered.set_index('id')
    if selected not in by_id.index:
        selected = by_id.index[0]
    origin = by_id.loc[selected]
    try:
        routes[selected] = journey((float(origin.lat), float(origin.lon)), destination[1:], mode, travel_date)
    except (RequestException, ValueError, TypeError, KeyError, IndexError):
        routes.pop(selected, None)
        st.warning('No route returned for this apartment and workplace. Retry or enter the trip details below.')
    # Start from listing data only. Never carry HB fares or station times into workplace results.
    joined = filtered.copy()
    joined['travel_date'] = travel_date
    prefix = {'Public transport': 'pt', 'Bike': 'bike', 'Car': 'car', 'Motorbike': 'motorbike'}[mode]
    joined[prefix + '_minutes'] = joined.id.map({i: r[0] for i, r in routes.items()})
    joined[prefix + '_km'] = joined.id.map({i: r[1] for i, r in routes.items()})
    prices = valid_pass_prices(fare_class=fare_class, annual=annual, today=travel_date)
    rates = {**prices.set_index('fare_level').transport_monthly.to_dict(), 0: 0.0}
    joined['transport_monthly'] = joined.id.map({i: rates.get(r[2]) for i, r in routes.items()})
    st.caption(f'Routes start at the listing coordinates and end at {destination_name}. '
               'Select apartments to compare their routes. Address search: swisstopo. '
               'Road routes: OSRM / © OpenStreetMap contributors.')
else:
    joined = filtered.merge(transport, on='municipality', how='left', validate='many_to_one')
    joined['time_source'] = 'Timetable'
    joined.loc[joined.pt_minutes.isna(), 'time_source'] = 'Missing'
    # Zürich city has no station route, so we estimate the time from the distance to HB
    in_zurich = (joined.municipality == 'Zürich') & joined.pt_minutes.isna()
    joined.loc[in_zurich, 'pt_minutes'] = estimate_zurich_pt_minutes(joined.loc[in_zurich, 'lat'],
                                                                     joined.loc[in_zurich, 'lon'])
    joined.loc[in_zurich & joined.pt_minutes.notna(), 'time_source'] = 'Estimate (distance to HB)'

# --- 4. Interactive map (left) and apartment preview column (right) ---
st.subheader('Apartment locations')
map_col, preview_area = st.columns([1.7, 1], gap='medium')
coordinates = filtered.loc[filtered.lat.between(-90, 90) & filtered.lon.between(-180, 180),
                           ['id', 'lat', 'lon', 'municipality']]
if coordinates.empty:
    map_col.info('No matching listings have mappable coordinates.')
else:
    # One pickable marker per location. The preview selector exposes every unit at that pin.
    pins = coordinates.drop_duplicates(['lat', 'lon'])
    bounds = pins[['lon', 'lat']]
    view = pdk.data_utils.compute_view([bounds.min().tolist(), bounds.max().tolist()])
    view.zoom = min(view.zoom - 1, 15)
    layer = pdk.Layer('ScatterplotLayer', pins, id='apartments', get_position='[lon, lat]',
                      pickable=True, auto_highlight=True, get_fill_color=[165, 62, 78, 215],
                      radius_min_pixels=7, radius_max_pixels=7, stroked=True,
                      get_line_color=[255, 255, 255], line_width_min_pixels=1)
    map_col.pydeck_chart(pdk.Deck(layers=[layer], initial_view_state=view, map_style=None,
                             tooltip={'text': '{municipality} · Click to preview'}),
                    key='apartment_map', on_select=select_map_pin, selection_mode='single-object',
                    alt='Clickable map of filtered apartment listings')
    map_col.caption(f'Click a pin to preview an apartment. {len(coordinates):,} of {len(filtered):,} matching listings mapped.')

# --- 5. Public transport ranking and municipality comparison (or vehicle table) ---
if mode == 'Public transport':
    if destination:
        st.caption(f'Timetable search for {travel_date} at 08:00, including access and transfer time. '
                   'Monthly pass estimates use ZVV zones of the scheduled transit stops. Rankings cover checked routes.')
    else:
        st.caption('Travel times: municipality station → Zürich HB, not door to door. '
                   'Pass prices and route-zone counts come from the team CSVs; expired tariffs are excluded.')
    # Only rank flats that have a valid fare (and a travel time whenever time has a cost).
    needs_time = days > 0 and hourly > 0
    ready = joined.transport_monthly.notna() & (joined.pt_minutes.notna() | (not needs_time))
    ranked = joined.loc[ready].copy()
    # Compute monthly cash cost, commuting time cost, total cost and fair-rent score per listing.
    results = []
    for row in ranked.itertuples():
        duration = float(row.pt_minutes) if pd.notna(row.pt_minutes) else None
        cost = calculate_monthly_cost(float(row.rent_gross), float(row.transport_monthly), duration, int(days), hourly)
        cost['score'] = calculate_ranking_score(cost['total_cost_monthly'], float(row.rent_gross), float(row.fair_rent), p)
        results.append(cost)
    if results:
        for column in results[0]:
            ranked[column] = [item[column] for item in results]
        sort_column = sort_columns[rank_by]
        ranked = ranked.sort_values([sort_column, 'id'])
        # Aggregate the same eligible listing rows and costs used by the ranking.
        town_medians = ranked.groupby('municipality').agg(
            apartments=('id', 'size'), rent_gross=('rent_gross', 'median'),
            cash_cost_monthly=('cash_cost_monthly', 'median'),
            total_cost_monthly=('total_cost_monthly', 'median'), score=('score', 'median'))
        st.subheader('Municipality comparison')
        st.caption('Monthly medians for apartments with a valid fare. Travel time is required when it affects the total.')
        st.dataframe(town_medians.sort_values(sort_column).rename_axis('Municipality').rename(columns={
            'apartments': 'Apartments', 'rent_gross': 'Gross rent (CHF)', 'cash_cost_monthly': 'Rent + transport (CHF)',
            'total_cost_monthly': 'Total including time (CHF)', 'score': 'Fair-rent score'}).round(2),
            column_config=TOWN_COLUMNS)
        st.subheader('Ranked apartments')
        st.caption(f'Sorted by {rank_by.lower()}, lowest first.')
        if 'time_source' not in ranked:
            ranked['time_source'] = 'Timetable'
        st.dataframe(ranked[['id', 'municipality', 'rooms', 'surface_m2', 'rent_gross', 'fair_rent', 'verdict',
                            'pt_minutes', 'transport_monthly', 'cash_cost_monthly', 'time_cost_monthly',
                            'total_cost_monthly', 'score', 'time_source', 'travel_date', 'url']].reset_index(drop=True),
                     column_config=RANKING_COLUMNS, hide_index=True)
    if destination:
        st.caption(f'{int(joined.transport_monthly.notna().sum())} priced routes among {int(joined.id.isin(routes).sum())} retrieved workplace journeys. '
                   'Choose another map pin or apartment to check its journey.')
    else:
        st.caption(f'{len(ranked)} apartments can be ranked; {len(joined) - len(ranked)} lack a required fare or travel time.')
    if not destination and not ready.all():
        with st.expander('Listings excluded from public transport ranking'):
            st.dataframe(joined.loc[~ready, ['id', 'municipality', 'rent_gross', 'fair_rent', 'url']],
                         column_config=RANKING_COLUMNS, hide_index=True)
        st.info('For a personal estimate, select an excluded apartment and enter its missing commute details.')
else:
    st.subheader('Choose an apartment for your vehicle cost calculation')
    st.dataframe(filtered[['id', 'municipality', 'rooms', 'surface_m2', 'rent_gross', 'fair_rent', 'verdict', 'url']],
                 column_config=RANKING_COLUMNS, hide_index=True)

# --- 6. Selected apartment preview card (photo, address and live Flatfox link) ---
detail_order = list(ranked.id) + list(filtered.loc[~filtered.id.isin(ranked.id), 'id']) if mode == 'Public transport' else list(filtered.id)
options = filtered.set_index('id').loc[detail_order]
pin_id = st.session_state.get('pin_id')
if pin_id in options.index:
    pin = options.loc[pin_id]
    options = options[(options.lat == pin.lat) & (options.lon == pin.lon)]
    preview_area.button('Browse all matching apartments', on_click=clear_pin)
else:
    clear_pin()
if st.session_state.get('apartment_choice') not in options.index:
    st.session_state.apartment_choice = options.index[0]
listing_id = preview_area.selectbox('Apartment', options.index.tolist(), key='apartment_choice',
    format_func=lambda i: f'{i} — {options.loc[i, "municipality"]} — CHF {options.loc[i, "rent_gross"]:,.0f}')
flat = joined[joined.id == listing_id].iloc[0]
info_col = preview_area.container(border=True)
with info_col:
    preview = fetch_listing_preview(int(listing_id))
    if preview and preview['photo']:
        st.image(preview['photo'], width='stretch', caption='Listing photo · Flatfox')
    else:
        st.caption('Listing photo unavailable from Flatfox.')
    info_col.subheader((preview or {}).get('address') or flat.municipality)
    if not (preview or {}).get('address'):
        info_col.caption('Street address unavailable from Flatfox.')
    info_col.write(f'{flat.rooms:g} rooms · {flat.surface_m2:g} m² · Gross rent CHF {flat.rent_gross:,.0f}/month')
    # Model verdict next to the real cost: red when the rent is above the fair rent.
    info_col.metric(f'Model fair rent · {flat.verdict}', f'CHF {flat.fair_rent:,.0f}',
                    delta=f'{flat.rent_gross - flat.fair_rent:+,.0f} CHF asking rent vs model',
                    delta_color='inverse')
    preview_total = info_col.empty()
    info_col.caption('Monthly gross rent + transport + the value you assign to commuting time.')
    info_col.link_button('View listing on Flatfox', flat.url)

# --- 7. Detailed monthly cost breakdown and bar chart for the selected apartment ---
st.subheader('Apartment details and cost breakdown')
r1, r2, r3 = st.columns(3)
r1.metric('Gross rent', f'CHF {flat.rent_gross:,.0f}')
r2.metric('Model fair rent', f'CHF {flat.fair_rent:,.0f}')
r3.metric('Model verdict', flat.verdict, delta=f'{flat.rent_gross - flat.fair_rent:+,.0f} CHF vs model',
          delta_color='inverse')
if flat.model_training_listing:
    st.caption('This listing was in the model training set.')

if mode == 'Public transport':
    minutes, monthly = flat.pt_minutes, flat.transport_monthly
    if not destination and flat.municipality == 'Zürich' and pd.notna(monthly):
        info_col.caption(f'Zürich city pass to HB (within zone 110) · CHF {monthly:,.2f}/month.')
    if (pd.isna(minutes) and needs_time) or pd.isna(monthly):
        with preview_area.expander('Enter missing commute details'):
            st.caption('These inputs apply to the selected apartment and fare only.')
            if pd.isna(minutes) and needs_time:
                minutes = st.number_input('One-way commute (minutes)', min_value=0.0, value=None,
                                          key=f'pt_minutes_{listing_id}_{route_scope}')
            if pd.isna(monthly):
                monthly = st.number_input('Monthly equivalent fare (CHF)', min_value=0.0, value=None,
                                          key=f'pt_fare_{listing_id}_{fare_class}_{annual}_{route_scope}')
        if monthly is None or (needs_time and minutes is None):
            if monthly is None:
                preview_total.metric('Gross rent / month · fare pending', f'CHF {flat.rent_gross:,.2f}')
            else:
                preview_total.metric('Rent + pass / month · time pending', f'CHF {flat.rent_gross + monthly:,.2f}')
            if destination and pd.notna(flat.pt_minutes) and pd.isna(flat.transport_monthly):
                st.warning(f'Timetable found: {flat.pt_minutes:g} minutes one way. A ZVV pass price could not be '
                           'matched to this itinerary. Enter the monthly fare under “Enter missing commute details”.')
            else:
                st.warning('A complete cost cannot be calculated for this apartment: its route time or valid tariff is missing.')
            st.stop()
        info_col.caption('Includes your manually entered commute details.')
    elif pd.notna(minutes):
        if not destination and flat.get('time_source') == 'Estimate (distance to HB)':
            st.write(f'Apartment → {destination_name}: about {minutes:g} minutes one way by tram/bus. '
                     'Estimated from the distance to HB, not from a timetable.')
        else:
            start = 'Apartment' if destination else flat.station
            st.write(f'{start} → {destination_name}: {minutes:g} minutes one way. Timetable date: {flat.travel_date}.')
else:
    # Do not invent vehicle prices or infer motorbike travel time from a car route.
    prefix = mode.lower() if destination or mode != 'Motorbike' else None
    km = flat.get(f'{prefix}_km') if prefix else None
    time = flat.get(f'{prefix}_minutes') if prefix else None
    key = f'{listing_id}_{mode}_{route_scope}'
    if destination:
        st.caption(f'Apartment → {destination_name}. Distance and time follow the selected road route. '
                   + ('Motorbike estimates use the car road profile.' if mode == 'Motorbike' else ''))
    elif pd.isna(km) or pd.isna(time):
        # No stored route for this apartment: ask the OpenStreetMap router (OSRM, no API key needed).
        try:
            time, km = road_route_to_hb(float(flat.lat), float(flat.lon), mode)
            st.caption('Apartment → Zürich HB by road, calculated automatically. You can change the values. '
                       + ('Motorbike uses the car road profile. ' if mode == 'Motorbike' else '')
                       + 'Road routes: OSRM / © OpenStreetMap contributors.')
        except (RequestException, ValueError, TypeError, KeyError, IndexError):
            st.caption('The road route to Zürich HB could not be calculated. Enter distance and time below.')
    else:
        st.caption('Stored routes are from the municipality station to Zürich HB.')
    distance = st.number_input('One-way route distance (km)', min_value=0.0, value=float(km) if pd.notna(km) else None, key=key+'km')
    minutes = st.number_input('One-way route time (minutes)', min_value=0.0, value=float(time) if pd.notna(time) else None, key=key+'time')
    if mode == 'Car':
        energy = car_energy_rate()
        if distance is not None and energy is not None:
            fuel_only = calculate_transport_cost('car', distance, int(days), energy)
            st.metric('Monthly driving energy cost', f"CHF {fuel_only['energy_monthly']:,.2f}")
            st.caption(f"{fuel_only['monthly_km']:,.1f} km/month including the return journey.")
    else:
        energy = st.number_input('Energy/fuel cost per km (CHF; enter 0 for a regular bike)', min_value=0.0, value=None, key=mode+'energy')
    if mode == 'Car':
        with st.expander('Car ownership estimates · edit your costs'):
            st.caption('Swiss reference case: Peugeot 208, CHF 27,100 list price. These editable benchmarks apply to every car. '
                       '[Allianz Switzerland, 2022 example and cost guide](https://www.allianz.ch/de/privatkunden/ratgeber/mobilitaet/unterhaltskosten-auto.html)')
            maintenance = st.number_input('Service and repairs per km (CHF)', min_value=0.0, value=0.08,
                                          help='Midpoint of CHF 600–1,000 per 10,000 km.')
            insurance = st.number_input('Annual insurance premium (CHF)', min_value=0.0, value=1010.50,
                                        help='Reference midpoints for liability plus comprehensive cover. Use your policy premium if known.')
            tax = st.number_input('Annual vehicle tax (CHF)', min_value=0.0, value=199.0)
            depreciation = st.number_input('Annual depreciation (CHF)', min_value=0.0, value=2710.0,
                                           help='Estimated yearly loss of resale value. Default assumes 10% of CHF 27,100.')
            parking = st.number_input('Monthly parking cost (CHF)', min_value=0.0, value=0.0,
                                      help='Assumes free parking until you enter a monthly charge.')
        ownership = insurance + tax + depreciation
    else:
        maintenance = st.number_input('Maintenance per km (CHF)', min_value=0.0, value=None, key=mode+'maintenance')
        ownership = st.number_input('Annual insurance, vehicle taxes and depreciation (CHF)', min_value=0.0, value=None, key=mode+'ownership')
        parking = st.number_input('Monthly parking cost (CHF)', min_value=0.0, value=None, key=mode+'parking')
    if any(value is None for value in [distance, minutes, energy, maintenance, ownership, parking]):
        preview_total.metric('Estimated real cost / month', 'Awaiting vehicle inputs')
        st.info('Complete all vehicle inputs, using 0 where a cost does not apply.')
        st.stop()
    vehicle = calculate_transport_cost(mode.lower(), distance, int(days), energy, maintenance, ownership, parking)
    monthly = vehicle['transport_cost_monthly']
    st.caption('Full vehicle ownership cost is included, even with zero commuting days. Depreciation is loss of value, not a monthly bill. '
               'Do not include energy, maintenance or parking twice.')

duration = float(minutes) if pd.notna(minutes) else None
cost = calculate_monthly_cost(float(flat.rent_gross), float(monthly), duration, int(days), hourly)
preview_total.metric('Estimated real cost / month', f'CHF {cost["total_cost_monthly"]:,.2f}')
score = calculate_ranking_score(cost['total_cost_monthly'], float(flat.rent_gross), float(flat.fair_rent), p)
a, b, c = st.columns(3)
a.metric('Transport / month', f'CHF {monthly:,.2f}')
b.metric('Rent + transport', f'CHF {cost["cash_cost_monthly"]:,.2f}')
c.metric('Commuting time value', f'CHF {cost["time_cost_monthly"]:,.2f}')
st.metric('Total including time', f'CHF {cost["total_cost_monthly"]:,.2f}')
st.metric('Ranking score', f'{score:,.2f}')
# Use the calculated components directly so the bars sum to the displayed total.
breakdown = pd.DataFrame({
    'Component': ['Gross rent', 'Transport', 'Commuting time value'],
    'CHF per month': [cost['rent_monthly'], cost['transport_cost_monthly'], cost['time_cost_monthly']]
})
bars(breakdown, 'Component', 'CHF per month')
st.caption('Score = total cost + p × (actual gross rent − predicted gross rent). Lower is better; the score is not an expense. '
           'Vehicle totals can include depreciation.')
