# Where Should I Live?

University of St. Gallen — FCS Group Project 07.01

## Project idea

We are developing an app to help people working near Zürich HB compare
apartments in the ZVV area.

The planned app compares:
- Actual rent.
- Public transport pass costs.
- Commuting time valued using the user's salary.
- Actual rent versus a predicted fair-rent benchmark.

The aim is to show how a cheaper apartment can become less attractive
once transport costs and commuting time are considered.

## Overview

The app reads 1,411 real Flatfox listings from `data/wohnungen.db`, uses our saved Random Forest model (`model.joblib`) for gross fair-rent predictions, and combines municipality transport data, ZVV tariff CSVs and live routing APIs. It never reads `data/test_listings.csv` or inserts fictional listing/route values.

The interactive PyDeck map shows all listings matching your room, municipality and budget filters. For public transport, the town comparison shows the count and median costs of apartments with enough data to calculate the total. You can rank apartments by rent plus transport, total including commuting time, or the fair-rent preference score. An expandable model box explains the Random Forest benchmark (held-out MAE vs. municipality-average baseline and feature importance).

Select an apartment (from the map or dropdown) to inspect its monthly gross rent, transport cost, commuting time value, fair-rent verdict and cost breakdown chart. For bike, motorbike and car, missing routes to Zürich HB are fetched automatically via OSRM (with manual fallback if offline), and car fuel costs can be calculated from built-in reference models, the bundled US EPA catalogue or custom inputs, alongside editable Allianz Switzerland ownership benchmarks.

Click a map pin to see the listing's public Flatfox address, cover photo
when available, and estimated monthly cost. Units sharing coordinates
appear in the apartment selector at that pin. Photos and addresses are
looked up by listing ID and cached for 15 minutes. Cost estimates use the
saved rent and your current commuting preferences. For uncovered public
transport routes, you can enter a one-way time and monthly fare in the
preview. These personal inputs apply to the selected apartment only.

The model predicts CHF/m²; `real_data.py` multiplies by living area.
It reproduces the notebook's original training/test split to recover the
training year median (2012) and held-out MAE (CHF 530.01). Training listings
are labelled; their predictions are not independent valuations. The
notebook/model/original training CSV must be updated together. Ideally,
the ML owner should export a preprocessing pipeline and evaluation metadata.

Public transport ranking requires a currently valid fare. A travel time is
also required when office days and the hourly value of time are both positive.
For Zürich city, the estimate assumes a trip to HB within zone 110, using the
two-zone fare for the selected pass and class. The recorded route times cover
only part of the region. Route matching tolerates case and a trailing “ZH”,
and maps a few Flatfox place names to their town (for example “Glattpark
(Opfikon)” to Opfikon and “Zürich-Seebach” to Zürich).

Zürich city has no recorded station route, so each Zürich apartment gets an
estimated travel time to HB: 5 minutes to reach the stop and wait, plus the
straight-line distance × 1.3 at an average tram/bus speed of 18 km/h. The
app labels these times “Estimate (distance to HB)”. Listings labelled Zürich
but more than 8 km from HB get no estimate. Real timetable times for Zürich
should replace this estimate when they are collected.
[ZVV zone rules](https://www.zvv.ch/en/fahrplan-und-informationen/zonen-zonenplaene.html)
and [NetworkPass fares](https://www.zvv.ch/en/travelcards-and-tickets/travelcards/network-pass.html).
Travel times are station-to-HB, not apartment-to-office. Timetable dates
are displayed. Refresh transport data as needed; listings are snapshots.

Stored bike/car route columns are read when available; otherwise road routes
to Zürich HB are requested automatically via OSRM / OpenStreetMap (with manual
override if desired or offline). Car fuel and ownership defaults cite public
Swiss/EPA references and remain fully editable; bike and motorbike cost inputs
are entered by the user. Full vehicle ownership costs include depreciation, so
they are not described as cash bills.

### Run the application

Use Python 3.12 so the installed `scikit-learn==1.9.0` matches the saved `model.joblib`.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

On macOS, once `.venv` is created in the repository folder, you can also double-click `Launch_App.command`.

> **Note on ZVV timetable and tariff validity (from 13 December 2026):**
> The bundled ZVV NetworkPass tariffs in `zvv_pass_prices.csv` are valid for the 2025/2026 timetable period (`2025-12-14` to `2026-12-12`). Because the annual Swiss/ZVV timetable changes on **13 December 2026**, official fares and timetable data for the new period are not bundled in this submission. By design, the app checks tariff validity dates and excludes expired fares rather than displaying outdated or unverified prices. When running the app on or after 13 December 2026 (or querying a custom workplace whose next weekday timetable date falls on/after 13 December), public-transport rankings will have no active bundled fares until `zvv_pass_prices.csv` is updated; users can still enter a manual monthly fare in the apartment preview or use the Bike, Motorbike and Car modes.

### Refresh public transport data

```bash
python -c "from transport_pipeline import build_pt_database, update_pass_prices; build_pt_database(); update_pass_prices()"
```

Internet access is required. Route failures remain missing. Tariffs come
from the team's CSV, with its source URLs and validity dates; updating the
route database does not fetch newer tariffs automatically.

### Validate

```bash
python -m unittest -v test_costs test_real_data
```

Integration checks cover the actual listing/model snapshot, notebook MAE,
missing routes, expired prices, annual pass conversion and Streamlit mode changes.

## Repository files

| File / Folder | Purpose |
| --- | --- |
| `app.py` | Main Streamlit web application (filters, map, ranking, ML model box, cost breakdown) |
| `real_data.py` | SQLite listing loader, ML preprocessing/predictions, ZVV tariff & route joins |
| `costs.py` | Monthly cash/time cost, hourly time valuation and fair-rent ranking score functions |
| `transport_modes.py` | Monthly cost model for bike, motorbike and car (energy, maintenance, ownership, parking) |
| `car_fuel.py` | Car fuel-rate selector (starter VW models, US EPA catalogue, custom L/100 km & CHF/L) |
| `workplace.py` | Live Swiss workplace geocoding (swisstopo), ÖV routing (transport.opendata.ch) & OSRM road routing |
| `listing_preview.py` | On-demand Flatfox public address and cover photo preview for selected map pins |
| `transport_pipeline.py` | Collects station-to-HB public transport times and builds `transport.db` |
| `ml_model.ipynb` | Random Forest training, baseline comparison (MAE 530 vs. 902 CHF) and model export |
| `model.joblib` | Trained scikit-learn 1.9.0 Random Forest model |
| `Flatfox_protocollAPI.ipynb` | Flatfox API extraction, cleaning and SQLite export (`data/wohnungen.db`) |
| `transport_steps.ipynb` | Step-by-step notebook for running the transport data pipeline |
| `data/` | `wohnungen.db` (1,411 listings), `flatfox_zurich.csv`, `zvv_stop_zones.csv`, `epa_cars.csv.gz` (plus legacy `test_listings.csv`, unused by the app) |
| `transport.db` | Collected station-to-HB route-time snapshot (SQLite) |
| `municipalities.csv` | Municipality stations and ZVV route-zone counts |
| `zvv_pass_prices.csv` | Official ZVV NetworkPass monthly/annual fares with validity dates |
| `test_costs.py` | 9 unit tests for the cost and ranking functions |
| `test_real_data.py` | 8 integration tests covering real data, ML predictions, routing and Streamlit UI |
| `example.py` | Standalone CLI example demonstrating the cost and score formulas |
| `requirements.txt` | Pinned Python 3.12 dependencies (`requirements_app.txt` references it) |
| `Launch_App.command` | macOS launcher script using `.venv/bin/python` |
| `AI_LOG.csv` | Complete log of GenAI usage across team members, dates, tools and files |

## Setup

1. Install Python 3 and GitHub Desktop.
2. Clone https://github.com/nicolamorandini/Project_repo.
3. Open the cloned Project_repo folder in VS Code.
4. Open Terminal → New Terminal.

The cost example and cost tests use only Python's standard library.
No additional packages are needed to run them.

## Run the cost example

From the Project_repo folder:

```bash
python3 example.py
```

The output separates:
- Monthly rent and transport spending.
- Monthly commuting hours.
- The monetary value assigned to commuting time.
- Total monthly cost including time.
- Fair-rent preference scores.

The example uses fictional inputs, not real apartment or tariff data.
Changing the inputs in example.py changes the results.

## Run the cost tests

```bash
python3 -m unittest -v test_costs
```

Expected result: nine tests pass, ending with OK.

The tests cover the worked example, annual-pass conversion, remote
working, zero time valuation, invalid inputs and ranking behaviour.

## Cost calculation

All monetary amounts are in CHF.

```text
Monthly commuting hours =
2 × one-way commuting minutes × office days per month / 60

Monthly time cost =
monthly commuting hours × hourly time value

Monthly cash cost =
actual monthly rent including charges + monthly transport cost

Total monthly cost including time =
monthly cash cost + monthly time cost
```

An annual pass is converted to a monthly equivalent by dividing its
price by 12.

The salary-based estimate is:

```text
Hourly time value =
annual salary / (52 × weekly working hours) × time-value fraction
```

Annual salary should include any 13th salary payment.
The time-value fraction ranges from 0 to 1.

The value of commuting time is a modelling assumption.
It is not an additional bill paid by the user.

## Fair-rent ranking score

```text
Score =
total monthly cost + p × (actual monthly rent − predicted fair rent)
```

Lower scores rank first.

- p = 0: rank only by total monthly cost.
- p > 0: additionally reward underpricing and penalise overpricing.

This score is not an expense. Cash costs and the ranking score should
be displayed separately.

Actual and predicted rents must use the same basis: both including
charges or both excluding charges. The user's rent budget should be
applied before ranking.

Fair-rent predictions use the saved model from the ML workstream.

## Transport workflow

The transport pipeline requires pandas and requests. In an activated
Python virtual environment, install them with:

```bash
python3 -m pip install pandas requests
```

The following commands check the input files, collect public transport
data and import the pass prices:

```bash
python3 -c "from transport_pipeline import check_input_files; check_input_files()"
python3 -c "from transport_pipeline import build_pt_database; build_pt_database()"
python3 -c "from transport_pipeline import update_pass_prices; update_pass_prices()"
```

Run these commands from the repository root. They create or update
transport.db. Travel-data collection requires an internet connection.

These transport commands have not been validated as part of the
cost-module tests.

## Data sources and limitations

Project sources:
- Flatfox public API for apartment listings.
- transport.opendata.ch for public transport travel times.
- Official ZVV/SBB information for transport tariffs.

The transport workflow measures journeys from a municipality's station
to Zürich HB. It does not yet include the apartment-to-station journey.

Missing travel times or prices must not be treated as zero.
Tariff validity is enforced automatically: `zvv_pass_prices.csv` covers the
2025/2026 timetable period through `2026-12-12` (the annual Swiss/ZVV
timetable change takes place on `2026-12-13`, so fares for the new period
must be added to `zvv_pass_prices.csv` before automatic public-transport
rankings work past that date). Route-zone counts need verification.

Predicted fair rent is a statistical benchmark, not a guarantee of
an apartment's true value.

Municipal taxes and additional transport modes are optional extensions.

## Team responsibilities

- **Paul Berkmann:** rent data extraction, cleaning and SQLite database (`Flatfox_protocollAPI.ipynb`, `data/wohnungen.db`).
- **Jan-Nicklas Bentz:** transport data pipeline, ZVV tariffs and initial map/Streamlit UI (`transport_pipeline.py`, `transport_steps.ipynb`, `transport.db`, `app.py`).
- **Nicola Morandini:** fair-rent ML model, Zürich city travel-time estimation, ML UI integration, OSRM auto-routing and repository maintenance (`ml_model.ipynb`, `model.joblib`, `real_data.py`, `app.py`).
- **Jordi Martinez:** cost and vehicle models, full real-data app integration, workplace routing, automated tests and documentation (`costs.py`, `transport_modes.py`, `car_fuel.py`, `workplace.py`, `listing_preview.py`, `real_data.py`, `app.py`, `test_*.py`, `README.md`).

## AI assistance and contributions

GenAI tools (ChatGPT and Claude, plus Antigravity/Gemini for comments and documentation) were used as coding assistants alongside the team's own design, implementation and testing. Relevant files acknowledge this assistance in their header comments and all uses are recorded transparently in [`AI_LOG.csv`](AI_LOG.csv) (date, team member, tool, purpose, files, and whether generated code was used). Team contributions and GenAI reflection are presented in the project video.

### Workplace journeys

Enter a Swiss workplace street, number and town in the sidebar and check the
matched address. A blank field selects the existing Zürich HB station-based
comparison. With a workplace selected, each new apartment selection routes
from its listing coordinates. The public transport ranking compares apartments
checked for that workplace. Changing the destination starts a new comparison.

Swiss address search uses [swisstopo](https://www.geo.admin.ch/). Public
transport uses [Transport API](https://transport.opendata.ch/) connections
for the next Tuesday at 08:00, including the walking legs. NetworkPass prices
are estimates from the listed transit stops, the selected class and pass,
and the tariff validity date. The bundled stop lookup contains the unambiguous
single-zone entries from the [ZVV stop directory (15 December 2024)](https://www.zvv.ch/content/dam/zvv/publikationen/verzeichnisse/haltestellen-zonen.pdf).
Express services may cross additional zones between stops. Unmatched stops
or expired tariffs require a fare input for the selected apartment.

Bike and car estimates use [OSRM / OpenStreetMap](https://routing.openstreetmap.de/).
Motorbike uses the car road profile as an approximation. The vehicle calculator
applies your cost assumptions to the returned route length and time.
