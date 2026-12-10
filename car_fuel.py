"""Petrol and diesel fuel-cost inputs for the Streamlit commute estimate.

Jordi Martinez, with coding assistance from ChatGPT (2026-12-01). Details in AI_LOG.csv.
"""
import json
import math
from pathlib import Path

import pandas as pd
import streamlit as st

VW_SOURCE = 'https://www.volkswagen-newsroom.com/en/publications/presentations/annual-media-call-charts-volkswagen-brand-2943/download'
PRICE_SOURCE = 'https://www.globalpetrolprices.com/Switzerland/global_diesel/'
# Swiss national averages, CHF per litre, published 23 November 2026.
PRICES = {'Petrol': 1.878, 'Diesel': 2.282}
STARTER = {
    'Volkswagen Golf Life 1.5 TSI 85 kW, manual (2024)': ('Petrol', 5.3, VW_SOURCE),
    'Volkswagen T-Cross 1.0 TSI 70 kW, manual (2024)': ('Petrol', 5.4, VW_SOURCE),
}
CATALOGUE = Path(__file__).parent / 'data' / 'auto_data.json'


@st.cache_data
def read_catalogue(modified_ns):
    """Read a locally stored English Auto-Data.net full JSON export."""
    data = json.loads(CATALOGUE.read_text(encoding='utf-8'))
    cars = {}
    for brand in data['brands']['brand']:
        for model in brand.get('models', {}).get('model', []):
            for generation in model.get('generations', {}).get('generation', []):
                for car in generation.get('modifications', {}).get('modification', []):
                    fuel = {'petrol (gasoline)': 'Petrol', 'petrol': 'Petrol', 'diesel': 'Diesel'}.get(
                        car.get('fuel', '').lower())
                    if not fuel or 'plug-in' in car.get('powertrain', '').lower():
                        continue
                    try:
                        low = float(car.get('fuelConsumptionCombinedMin') or car['fuelConsumptionCombined'])
                        high = float(car.get('fuelConsumptionCombinedMax') or low)
                    except (ValueError, KeyError, TypeError):
                        continue
                    if 0 < low <= high and math.isfinite(high):
                        label = f"{brand['name']} {generation['name']} {car['engine']} ({car.get('yearstart', '')}) · {car['id']}"
                        cars[label] = (fuel, (low + high) / 2, 'https://api.auto-data.net/')
    return cars


@st.cache_data
def epa_cars():
    """Load the bundled compressed US EPA fuel-economy dataset."""
    return pd.read_csv(CATALOGUE.with_name('epa_cars.csv.gz'))


def car_energy_rate():
    """Render Streamlit inputs for selecting a car or fuel rate and return CHF/km (or None)."""
    # Start with built-in VW reference models and extend with an optional local JSON catalogue.
    cars = STARTER.copy()
    if CATALOGUE.exists():
        try:
            cars.update(read_catalogue(CATALOGUE.stat().st_mtime_ns))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            st.warning('Could not read the local vehicle catalogue. Starter cars and manual entry are available.')
    choice = st.selectbox('Car model and engine', ['Search US EPA catalogue', *sorted(cars), 'Other petrol or diesel car', 'Enter energy cost per km'],
                          index=None, placeholder='Search for your car or choose manual entry')
    if choice is None:
        return None
    if choice == 'Enter energy cost per km':
        return st.number_input('Energy cost per km (CHF)', min_value=0.0, value=None, format='%.3f')
    # Branch 1: searchable US EPA database filtered by make -> model year -> engine variant.
    if choice == 'Search US EPA catalogue':
        st.caption('US-market engines and EPA combined fuel ratings. Match your engine and transmission. '
                   'Adjust the pump price for your fuel grade.')
        catalogue = epa_cars()
        make = st.selectbox('Make', sorted(catalogue.make.unique()), index=None)
        if make is None:
            return None
        by_make = catalogue[catalogue.make == make]
        year = st.selectbox('Model year', sorted(by_make.year.unique(), reverse=True))
        variants = by_make[by_make.year == year].set_index('variant')
        choice = st.selectbox('Model and engine variant', sorted(variants.index), index=None)
        if choice is None:
            return None
        row = variants.loc[choice]
        fuel, consumption = row.fuel, float(row.litres)
        st.caption('[US EPA fuel economy data](https://www.fueleconomy.gov/feg/download.shtml)')
    # Branch 2: starter VW models or locally downloaded Auto-Data.net specifications.
    elif choice in cars:
        fuel, consumption, source = cars[choice]
        st.caption(f'{fuel} · Combined consumption from [vehicle specifications]({source}).')
    # Branch 3: manual fuel type and consumption entry.
    else:
        fuel = st.selectbox('Fuel type', list(PRICES))
        consumption = None
    litres = st.number_input('Consumption (L/100 km)', min_value=0.01, value=consumption, key='consumption_' + choice)
    price = st.number_input(f'{fuel} price (CHF/L)', min_value=0.001, value=PRICES[fuel], step=0.01,
                            format='%.3f', key='pump_price_' + fuel)
    st.caption(f'Default from the [Swiss average on 23 November 2026]({PRICE_SOURCE}). Enter your pump price to update it.')
    # Convert L/100 km and CHF/L into CHF/km.
    return litres * price / 100 if litres is not None else None


if __name__ == '__main__':
    # Optional CLI helper to download an Auto-Data.net JSON catalogue with a user access code.
    import getpass
    import os
    import tempfile

    import requests

    code = os.environ.get('AUTO_DATA_CODE') or getpass.getpass('Auto-Data.net access code: ')
    try:
        response = requests.get('https://api.auto-data.net/', params={'code': code, 'format': 'json', 'lang': 'en'},
                                timeout=120)
        response.raise_for_status()
        if not isinstance(response.json()['brands']['brand'], list):
            raise ValueError('Unexpected catalogue')
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise SystemExit('Catalogue download failed. Check your connection and access code.')
    with tempfile.NamedTemporaryFile(dir=CATALOGUE.parent, delete=False) as output:
        output.write(response.content)
    os.replace(output.name, CATALOGUE)
    print('Vehicle catalogue saved. Refresh the app to use it.')
