"""Real listing, ML fair-rent model, and transport data adapters.

Developed by the team with coding assistance from ChatGPT (2026-11-28) and Claude (2026-12-01, 2026-12-08).
Details per change in AI_LOG.csv.
"""
from pathlib import Path
import sqlite3
import warnings
import joblib
import numpy as np
import pandas as pd
from sklearn.exceptions import InconsistentVersionWarning
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_absolute_error

BASE = Path(__file__).resolve().parent
FEATURES = ['rooms', 'surface_m2', 'year_built', 'year_missing', 'lat', 'lon']


def load_listings(base=BASE):
    """Read Paul's SQLite snapshot; never substitute the synthetic test CSV."""
    path = base / 'data/wohnungen.db'
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as conn:
        df = pd.read_sql_query('SELECT * FROM listings', conn)
    required = ['id', 'municipality', 'rooms', 'surface_m2', 'year_built', 'lat', 'lon', 'rent_gross', 'url']
    if not set(required).issubset(df.columns):
        raise ValueError('The listings table does not have the expected Flatfox columns.')
    # Convert numeric columns and keep only complete, positive, unique listings.
    for name in ['rooms', 'surface_m2', 'year_built', 'lat', 'lon', 'rent_gross']:
        df[name] = pd.to_numeric(df[name], errors='coerce')
    numeric = df[['rooms', 'surface_m2', 'lat', 'lon', 'rent_gross']]
    valid = np.isfinite(numeric).all(axis=1) & (df['rooms'] > 0) & (df['surface_m2'] > 0) & (df['rent_gross'] > 0)
    df = df.loc[valid].drop_duplicates('id').copy()
    # Unify English and German spelling of Zürich for municipality joins.
    df['municipality'] = df['municipality'].str.strip().replace({'Zurich': 'Zürich'})
    return df


def model_features(df, median):
    """Reproduce Nicola's feature order and training-only year imputation."""
    x = df.copy()
    x['year_missing'] = x['year_built'].isna().astype(int)
    x['year_built'] = x['year_built'].fillna(median)
    return x[FEATURES]


def predict_rents(listings, base=BASE):
    """Use the saved model, whose output is gross CHF/m², not monthly CHF.

    The notebook did not export preprocessing metadata. Reconstruct its
    exact split from its original CSV to recover the training median and MAE.
    This must be revised together with any future model/training-data update.
    """
    source = pd.read_csv(base / 'data/flatfox_zurich.csv')
    source = source[(source.rent_gross / source.surface_m2).between(10, 80)].copy()
    train, test = train_test_split(source, test_size=0.3, random_state=1)
    median = train.year_built.median()
    with warnings.catch_warnings():
        warnings.simplefilter('error', InconsistentVersionWarning)
        model = joblib.load(base / 'model.joblib')
    if list(model.feature_names_in_) != FEATURES:
        raise ValueError('Model features differ from the ML notebook; update the adapter.')
    test_predictions = model.predict(model_features(test, median)) * test.surface_m2
    mae = float(mean_absolute_error(test.rent_gross, test_predictions))
    # Same baseline as the notebook: average CHF/m² of the municipality in the training set
    # (overall average for towns not in the training set), times the living area.
    m2_price = train.rent_gross / train.surface_m2
    town_m2 = test.municipality.map(m2_price.groupby(train.municipality).mean()).fillna(m2_price.mean())
    baseline_mae = float(mean_absolute_error(test.rent_gross, town_m2 * test.surface_m2))
    importance = pd.Series(model.feature_importances_, index=FEATURES).sort_values(ascending=False)
    # Predict gross monthly rent = predicted CHF/m² × living area.
    result = listings.copy()
    result['fair_rent'] = model.predict(model_features(result, median)) * result.surface_m2
    # Flag rows that belonged to the 70% training split (not out-of-sample valuations).
    result['model_training_listing'] = result.id.isin(train.id)
    # Classify listings using the held-out MAE as the fair-price tolerance band.
    gap = result.rent_gross - result.fair_rent
    result['verdict'] = np.select([gap < -mae, gap > mae], ['Underpriced', 'Overpriced'], default='Within model error')
    return result, {'year_median': float(median), 'mae': mae, 'test_count': len(test),
                    'baseline_mae': baseline_mae, 'importance': importance}


def valid_pass_prices(base=BASE, fare_class=2, annual=False, today=None):
    """Return ZVV pass prices valid on the given date for the chosen class and billing period."""
    today = pd.Timestamp(today or pd.Timestamp.today().date())
    prices = pd.read_csv(base / 'zvv_pass_prices.csv')
    # Filter to the selected travel class and exclude tariffs outside their validity window.
    prices = prices[(prices.fare_class == fare_class) &
                    (pd.to_datetime(prices.valid_from) <= today) &
                    (pd.to_datetime(prices.valid_until) >= today)].copy()
    # Annual passes are converted to a monthly equivalent by dividing by 12.
    prices['transport_monthly'] = prices.annual_chf / 12 if annual else prices.monthly_chf
    return prices


# Zürich city is not in transport.db, so we estimate the trip from the
# apartment to Zürich HB: 5 minutes to walk to the stop and wait, then the
# straight-line distance x 1.3 (streets are not straight) at 18 km/h
# (average tram/bus speed). Listings more than 8 km away get no estimate.
ZURICH_HB = (47.3779, 8.5403)


def estimate_zurich_pt_minutes(lat, lon):
    """Estimated one-way public transport minutes from a Zürich apartment to HB."""
    km_north = (np.asarray(lat, dtype=float) - ZURICH_HB[0]) * 111.2
    km_east = (np.asarray(lon, dtype=float) - ZURICH_HB[1]) * 75.2
    distance = np.sqrt(km_north ** 2 + km_east ** 2)
    minutes = np.round(5 + distance * 1.3 / 18 * 60)
    return np.where(distance <= 8, minutes, np.nan)


def load_transport(base=BASE, fare_class=2, annual=False, today=None):
    """Join the team's route-zone CSV and valid tariff rows; preserve missing times."""
    places = pd.read_csv(base / 'municipalities.csv')
    # A journey within Zürich city to HB stays in zone 110, charged as two zones.
    # This supplies a fare only. Each apartment still has its own travel time.
    if 'Zürich' not in places.municipality.values:
        places = pd.concat([places, pd.DataFrame([{'municipality': 'Zürich',
                                                   'route_zone_count': 2}])], ignore_index=True)
    prices = valid_pass_prices(base, fare_class, annual, today)
    places['fare_level'] = places.route_zone_count.clip(upper=6)
    result = places.merge(prices, on='fare_level', how='left', validate='many_to_one')
    columns = ['municipality', 'pt_minutes', 'bike_minutes', 'car_minutes', 'bike_km', 'car_km', 'travel_date']
    path = base / 'transport.db'
    if path.exists():
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as conn:
            times = pd.read_sql_query('SELECT ' + ','.join(columns) + ' FROM transport_data', conn)
        result = result.merge(times, on='municipality', how='left', validate='one_to_one')
    else:
        for col in columns[1:]:
            result[col] = np.nan
    return result
