import sqlite3
from pathlib import Path
from contextlib import closing

import numpy as np
import pandas as pd
import streamlit as st
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.model_selection import KFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.metrics import mean_absolute_error

ROOT = Path(__file__).resolve().parent
TRANSPORT_DB = ROOT / "transport.db"

TRANSPORT_TABLES = {"transport_data", "municipality_pass_prices", "zvv_pass_prices"}

ALIASES = {
    "municipality": ("municipality", "city", "locality", "town", "place"),
    "rent": ("rent_gross", "gross_rent", "gross_rent_chf", "monthly_rent_chf", "monthly_rent", "rent_chf", "rent", "price_display", "price"),
    "rooms": ("rooms", "number_of_rooms", "num_rooms", "room_count"),
    "area": ("living_area_m2", "living_area", "living_space", "surface_living", "area_m2", "size_m2", "size", "area"),
    "year_built": ("year_built", "construction_year", "year_of_construction", "building_year"),
    "latitude": ("latitude", "lat", "geo_lat", "geo_latitude"),
    "longitude": ("longitude", "lon", "lng", "geo_lng", "geo_lon", "geo_longitude"),
    "title": ("title", "listing_title", "name", "address", "street"),
    "listing_id": ("listing_id", "id", "pk"),
    "url": ("url", "listing_url", "public_url"),
}
REQUIRED = ("municipality", "rent", "rooms", "area")


def open_db(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def quote_identifier(name):
    return '"' + name.replace('"', '""') + '"'


def column_mapping(columns):
    available = {str(col).strip().casefold(): col for col in columns}
    return {key: next((available[a] for a in aliases if a in available), None)
            for key, aliases in ALIASES.items()}


def discover_sources():
    sources = []
    for path in sorted(ROOT.iterdir()):
        if not path.is_file() or path.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
            continue
        try:
            with closing(open_db(path)) as db:
                tables = db.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')").fetchall()
                for (table,) in tables:
                    if table in TRANSPORT_TABLES or table.startswith("sqlite_"):
                        continue
                    columns = [r[1] for r in db.execute(f"PRAGMA table_info({quote_identifier(table)})")]
                    mapping = column_mapping(columns)
                    if all(mapping[key] is not None for key in REQUIRED):
                        sources.append((path, table))
        except sqlite3.Error:
            continue
    return sources


def municipality_key(series):
    return (series.astype("string").str.strip().str.casefold()
            .str.replace(r"\s+zh$", "", regex=True)
            .str.replace("–", "-", regex=False)
            .str.replace("zuerich", "zürich", regex=False))


def load_apartments(path, table):
    with closing(open_db(path)) as db:
        raw = pd.read_sql_query(f"SELECT * FROM {quote_identifier(table)}", db)
    lookup = {str(col).strip().casefold(): col for col in raw.columns}

    for names, allowed in [(("offer_type", "listing_type", "transaction_type"), {"rent", "rental", "miete", "for_rent"}),
                           (("object_category", "category", "property_type"), {"apartment", "flat", "wohnung", "apartments"})]:
        col = next((lookup[n] for n in names if n in lookup), None)
        if col is not None:
            raw = raw[raw[col].astype("string").str.strip().str.casefold().isin(allowed)]
    mapping = column_mapping(raw.columns)
    data = pd.DataFrame({key: raw[col] if col is not None else pd.Series(index=raw.index, dtype="object")
                         for key, col in mapping.items()})
    for col in ("rent", "rooms", "area", "year_built", "latitude", "longitude"):
        data[col] = pd.to_numeric(data[col], errors="coerce").replace([np.inf, -np.inf], np.nan)
    data["municipality"] = data["municipality"].astype("string").str.strip()
    data = data.dropna(subset=list(REQUIRED))
    data = data[(data["rent"] > 0) & (data["rooms"] > 0) & (data["area"] > 0) & (data["municipality"] != "")].copy()

    data["year_built"] = data["year_built"].where(data["year_built"].between(1700, pd.Timestamp.today().year))
    data["place_key"] = municipality_key(data["municipality"])

    has_id = data["listing_id"].notna() & data["listing_id"].astype(str).str.strip().ne("")
    data = pd.concat([data[has_id].drop_duplicates("listing_id"), data[~has_id]], ignore_index=True)
    data = data.drop_duplicates(subset=["municipality", "rent", "rooms", "area", "title", "latitude", "longitude", "listing_id"]).reset_index(drop=True)
    data["title"] = data["title"].fillna("Apartment")
    return data, str(mapping["rent"])


def load_transport(fare_class):
    with closing(open_db(TRANSPORT_DB)) as db:
        data = pd.read_sql_query("""
            SELECT t.municipality, t.pt_minutes, t.bike_minutes, t.car_minutes,
                   t.bike_km, t.car_km, t.travel_date, t.route_zone_count,
                   p.monthly_chf AS monthly_pass_chf,
                   p.annual_chf AS annual_pass_chf
            FROM transport_data AS t
            LEFT JOIN municipality_pass_prices AS p
              ON p.municipality = t.municipality AND p.fare_class = ?
        """, db, params=(fare_class,))
    data["place_key"] = municipality_key(data["municipality"])
    return data


def demo_data(fare_class):
    rng = np.random.default_rng(42)
    places = [("Winterthur", 47.50, 8.73), ("Uster", 47.35, 8.72), ("Dübendorf", 47.40, 8.62)]
    records = []
    for name, lat, lon in places:
        for i in range(30):
            rooms = float(rng.choice([2, 2.5, 3, 3.5, 4, 4.5]))
            area = round(rooms * 22 + rng.uniform(0, 15), 1)
            year = int(rng.integers(1960, 2025))
            rent = round(500 + area * 19 + (year - 1960) * 3 + rng.normal(0, 200))
            records.append(dict(municipality=name, title=f"Demo apartment {i + 1}", rent=rent,
                                rooms=rooms, area=area, year_built=year, listing_id=f"{name}-{i}", url=None,
                                latitude=lat + rng.normal(0, .005), longitude=lon + rng.normal(0, .005)))
    apartments = pd.DataFrame(records)
    apartments["place_key"] = municipality_key(apartments["municipality"])
    transport = pd.DataFrame({"municipality": [p[0] for p in places], "pt_minutes": [25, 20, 13],
                              "bike_minutes": [100, 65, 35], "car_minutes": [35, 30, 20],
                              "bike_km": [28, 18, 9], "car_km": [26, 20, 10],
                              "annual_pass_chf": [2000, 1500, 1000], "monthly_pass_chf": [210, 160, 110],
                              "travel_date": ["Fictional"] * 3, "route_zone_count": [6, 4, 3]})
    if fare_class == 1:
        transport[["annual_pass_chf", "monthly_pass_chf"]] *= 1.5
    transport["place_key"] = municipality_key(transport["municipality"])
    return apartments, transport


@st.cache_data(show_spinner=False)
def benchmark(data):
    data = data.copy()
    data["fair_rent"] = np.nan
    data["verdict"] = "Not evaluated"
    if len(data) < 15:
        return data, None, None, False

    numeric = ["rooms", "area"] + (["year_built"] if data["year_built"].notna().any() else [])
    features = numeric + ["place_key"]
    x = data[features]
    y = data["rent"]
    predictions = np.empty(len(data))
    baseline = np.empty(len(data))

    for train, test in KFold(n_splits=5, shuffle=True, random_state=42).split(x):
        prep = ColumnTransformer([
            ("numbers", SimpleImputer(strategy="median", add_indicator=True), numeric),
            ("location", OneHotEncoder(handle_unknown="ignore"), ["place_key"]),
        ])
        model = make_pipeline(prep, RandomForestRegressor(n_estimators=100, min_samples_leaf=3, random_state=42, n_jobs=1))
        model.fit(x.iloc[train], y.iloc[train])
        predictions[test] = model.predict(x.iloc[test])

        baseline[test] = (y.iloc[train] / data["area"].iloc[train]).mean() * data["area"].iloc[test]
    mae = mean_absolute_error(y, predictions)
    baseline_mae = mean_absolute_error(y, baseline)
    data["fair_rent"] = predictions
    difference = data["rent"] - data["fair_rent"]

    data["verdict"] = np.select([difference < -mae, difference > mae], ["Underpriced", "Overpriced"], default="Fair")
    return data, mae, baseline_mae, "year_built" in numeric


def calculate_costs(apartments, transport, mode, salary, days, pass_type, km_cost, parking):

    data = apartments.merge(transport.drop(columns="municipality"), on="place_key", how="inner", validate="many_to_one")
    if mode == "Public transport":
        data["one_way_minutes"] = data["pt_minutes"]
        data["annual_transport"] = data["annual_pass_chf"] if pass_type == "Annual pass" else 12 * data["monthly_pass_chf"]
    else:
        prefix = "bike" if mode == "Bicycle" else "car"
        data["one_way_minutes"] = data[f"{prefix}_minutes"]

        data["annual_transport"] = data[f"{prefix}_km"] * 2 * days * km_cost
        if mode == "Car":
            data["annual_transport"] += parking * days
    data["annual_rent"] = data["rent"] * 12
    data["annual_time"] = data["one_way_minutes"] * 2 * days / 60 * (salary / 2080)
    data["annual_cash"] = data["annual_rent"] + data["annual_transport"]
    data["annual_total"] = data["annual_cash"] + data["annual_time"]

    data["value_score"] = data["annual_total"] + 12 * (data["rent"] - data["fair_rent"])
    return data


def main():
    st.set_page_config(page_title="Where Should I Live?", page_icon="🏠", layout="wide")
    st.title("Where Should I Live?")
    st.caption("Compare rent, commuting costs and travel time to Zürich HB.")
    with st.sidebar:
        st.header("Your preferences")
        demo = st.checkbox("Demo mode (fictional data)", value=False)
        salary = st.number_input("Gross annual salary (CHF)", min_value=0, value=85000, step=5000)
        rooms = st.number_input("Desired rooms", min_value=1.0, value=3.0, step=0.5)
        room_match = st.radio("Room preference", ["At least", "Exactly"], horizontal=True)
        budget = st.number_input("Maximum monthly rent (CHF)", min_value=0, value=2500, step=100)
        days = st.slider("Commuting days per year", 1, 260, 220)
        mode = st.selectbox("Transport mode", ["Public transport", "Bicycle", "Car"])
        fare_class, pass_type, km_cost, parking = 2, "Annual pass", 0.0, 0.0
        if mode == "Public transport":
            fare_class = st.radio("Travel class", [2, 1], format_func=lambda c: f"{'1st' if c == 1 else '2nd'} class", horizontal=True)
            pass_type = st.selectbox("Subscription", ["Annual pass", "12 monthly passes"])
        elif mode == "Bicycle":
            km_cost = st.number_input("Bicycle cost per km (CHF)", min_value=0.0, value=0.10, step=0.05)
        else:
            km_cost = st.number_input("Car cost per km (CHF)", min_value=0.0, value=0.70, step=0.05)
            parking = st.number_input("Parking per commuting day (CHF)", min_value=0.0, value=10.0, step=1.0)
        ranking = st.radio("Rank by", ["Annual total cost", "Annual cash cost", "Value-adjusted score"])
    if demo:
        st.warning("DEMO: all apartment, route and fare data are fictional; not a real housing recommendation.")
        apartments, transport = demo_data(fare_class)
    else:
        sources = discover_sources()
        if not sources:
            st.info("No compatible apartment table found. Add the apartment SQLite database next to app.py, or enable Demo mode.")
            st.caption("Required fields: municipality, monthly rent, rooms and living area. Optional: year built, latitude, longitude, title, listing ID, URL.")
            st.stop()
        path, table = st.sidebar.selectbox("Apartment data source", sources, format_func=lambda s: f"{s[0].name} / {s[1]}")
        try:
            apartments, rent_field = load_apartments(path, table)
            transport = load_transport(fare_class)
        except (sqlite3.Error, pd.errors.DatabaseError, ValueError) as error:
            st.error(f"Could not load data: {error}")
            st.info("Check transport.db and run the transport notebook, including the pass-price step.")
            st.stop()
        st.caption(f"Apartment source: {path.name} / {table}. Rent field: {rent_field} (assumed CHF per month, consistent rent basis). Listing availability reflects the stored snapshot, not a live check.")
        if transport.empty:
            st.warning("transport.db has no municipality records. Run the transport notebook first.")
            st.stop()
    if apartments.empty:
        st.warning("No valid rental apartment records found.")
        st.stop()

    apartments = apartments[apartments["place_key"].isin(transport["place_key"])].reset_index(drop=True)
    if apartments.empty:
        st.warning("No apartment municipality matches the transport database. Check municipality names.")
        st.stop()
    with st.spinner("Evaluating rents..."):
        apartments, mae, baseline_mae, uses_year = benchmark(apartments)
    with st.expander("Machine learning: how fair rent is estimated"):
        st.write("Random Forest, five-fold out-of-fold predictions; baseline: mean rent per m² × living area. Asking rents are not verified market values.")
        if mae is None:
            st.warning("At least 15 valid listings are needed for the model. Fair rent is not available.")
        else:
            a, b, c = st.columns(3)
            a.metric("Listings", len(apartments))
            b.metric("Model MAE / month", f"CHF {mae:,.0f}")
            c.metric("Baseline MAE / month", f"CHF {baseline_mae:,.0f}")
            st.caption(f"Fair band: ± CHF {mae:,.0f}. Construction year {'included where available' if uses_year else 'unavailable and omitted'}. MAE is not a confidence interval.")
    costs = calculate_costs(apartments, transport, mode, salary, days, pass_type, km_cost, parking)
    room_filter = costs["rooms"].ge(rooms) if room_match == "At least" else costs["rooms"].eq(rooms)
    costs = costs[room_filter & costs["rent"].le(budget)].copy()
    if costs.empty:
        st.info("No apartments match these preferences. Try a different budget or room count.")
        st.stop()

    missing = costs["annual_total"].isna().sum()
    if missing:
        st.warning(f"{missing} matching listings have incomplete transport data and cannot be ranked by total cost.")
    key = {"Annual total cost": "annual_total", "Annual cash cost": "annual_cash", "Value-adjusted score": "value_score"}[ranking]
    if key == "value_score" and mae is None:
        st.warning("Fair rent unavailable; ranking by annual total cost instead.")
        key = "annual_total"
    costs = costs.sort_values(key, na_position="last").reset_index(drop=True)
    st.subheader("Municipality comparison")

    eligible = costs.dropna(subset=["annual_total"])
    if not eligible.empty:
        overview = eligible.groupby("municipality").agg(apartments=("rent", "size"), monthly_rent=("rent", "median"), annual_cash=("annual_cash", "median"), annual_total=("annual_total", "median"), value_score=("value_score", "median")).sort_values(key if key in ("annual_cash", "annual_total", "value_score") else "annual_total")
        st.dataframe(overview.round(0), use_container_width=True)
    else:
        st.info("Complete transport data is needed for the municipality ranking.")
    town = st.selectbox("Show apartments in", ["All municipalities"] + sorted(costs["municipality"].unique().tolist()))
    shown = costs if town == "All municipalities" else costs[costs["municipality"] == town]
    st.subheader("Apartment ranking")
    st.caption("All cost columns labelled annual include the indicated yearly expenses. Missing values are unavailable, not zero.")
    fields = {"municipality": "Municipality", "title": "Apartment", "rooms": "Rooms", "area": "Area m²", "rent": "Rent / month CHF", "fair_rent": "Fair rent / month CHF", "verdict": "Verdict", "one_way_minutes": "One-way min", "annual_transport": "Transport / year CHF", "annual_cash": "Cash / year CHF", "annual_time": "Time value / year CHF", "annual_total": "Total / year CHF", "value_score": "Value score / year CHF"}
    st.dataframe(shown[list(fields)].rename(columns=fields).round(1), hide_index=True, use_container_width=True)

    st.subheader("Apartment locations")
    coords = shown[shown["latitude"].between(-90, 90) & shown["longitude"].between(-180, 180)]
    if not coords.empty:
        st.map(coords[["latitude", "longitude"]])
        if len(coords) != len(shown):
            st.caption(f"{len(shown) - len(coords)} listings without valid coordinates are not mapped.")
    else:
        st.info("No listing coordinates available for the map.")
    st.subheader("Annual cost breakdown")
    selected = st.selectbox("Choose an apartment", shown.index.tolist(), format_func=lambda i: f"{shown.loc[i, 'municipality']} – {shown.loc[i, 'title']} (CHF {shown.loc[i, 'rent']:,.0f}/month) · #{i + 1}")
    row = shown.loc[selected]
    if pd.notna(row["annual_total"]):
        a, b, c = st.columns(3)
        a.metric("Cash cost / year", f"CHF {row['annual_cash']:,.0f}")
        b.metric("Time value / year", f"CHF {row['annual_time']:,.0f}")
        c.metric("Total cost / year", f"CHF {row['annual_total']:,.0f}")
        breakdown = pd.DataFrame({"Component": ["Rent", "Transport", "Time value"], "CHF per year": [row["annual_rent"], row["annual_transport"], row["annual_time"]]})
        st.bar_chart(breakdown, x="Component", y="CHF per year")
    else:
        st.info("Complete transport data is required for this cost breakdown.")
    url = row.get("url")
    if isinstance(url, str) and url.startswith(("https://", "http://")):
        st.link_button("Open original listing", url)
    with st.expander("Cost assumptions and limitations"):
        st.write("Cash cost = 12 × monthly rent + annual transport cost. Time value = two one-way trips × commuting days × gross hourly salary (annual salary / 2,080 hours). Total = cash + time value.")
        st.write("Optional value-adjusted score = total + 12 × (actual rent − fair rent). It is a ranking score, not a cash expense. Underpriced options receive a lower score; overpriced options a higher score.")
        st.write("Public transport assumes the selected pass is bought for the full year. Bicycle and car costs are editable assumptions per kilometre; car parking is added separately. No live traffic, home-to-station travel, municipal taxes or parking-search time. Routes are station to Zürich HB. The stored fares and travel dates are snapshots.")
        dates = transport["travel_date"].dropna().astype(str).unique().tolist()
        if dates:
            st.caption("Stored public transport reference date(s): " + ", ".join(sorted(dates)))


if __name__ == "__main__":
    main()
