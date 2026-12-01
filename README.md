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

## Combined app — 30 November 2026

The app now reads 1,411 real Flatfox listings from `data/wohnungen.db`,
uses Nicola's saved `model.joblib` for gross fair-rent predictions, and
joins municipality transport data and tariff CSVs. It never reads
`data/test_listings.csv` or inserts fictional listing/route values.

Jan's map shows the listings matching your room, municipality and budget
filters. For public transport, the town comparison shows the count and
median costs of apartments with enough data to calculate the total. Sort by
rent plus transport, total including time, or Jordi's fair-rent score.
Select an apartment to see its monthly rent, transport cost and commuting
time value in one chart. For bike, motorbike and car, enter the selected
apartment's missing route and ownership inputs to see its breakdown.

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

Bike/car route columns are read when available. Motorbike routes, missing
bike/car routes and vehicle ownership costs must be entered by the user.
There are no fictional vehicle price defaults. Full vehicle ownership costs
include depreciation, so they must not be described as cash bills.

### Run the integrated app

Use Python 3.12. The saved scikit-learn 1.9.0 model needs a newer environment
than the original Python 3.9 cost demo. Do not reuse that old environment.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

A Python 3.12 environment is already prepared in Jordi's `integrated_project`
folder. From that folder, run `.venv/bin/python -m streamlit run app.py`.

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

| File | Purpose |
| --- | --- |
| app.py | Real listing filters, public transport ranking and vehicle cost details |
| real_data.py | SQLite, ML preprocessing/predictions and transport joins |
| requirements.txt | Tested dependencies for Python 3.12 |
| transport.db | Collected route-time snapshot |
| costs.py | Monthly cost, hourly time value and ranking functions |
| example.py | Demonstrates the calculations with fictional inputs |
| test_costs.py | Nine automated checks for the cost functions |
| municipalities.csv | Municipality and transport-zone inputs |
| zvv_pass_prices.csv | Transport tariff inputs |
| transport_pipeline.py | Collects travel data and stores it in SQLite |
| transport_steps.ipynb | Notebook for the transport workflow |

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
Tariff validity and route-zone counts need verification.

Predicted fair rent is a statistical benchmark, not a guarantee of
an apartment's true value.

Municipal taxes and additional transport modes are optional extensions.

## Team responsibilities

- Paul Berkmann: rent data.
- Jan-Nicklas Bentz: transport data.
- Nicola Morandini: machine learning.
- Jordi Martinez: cost calculation and delivery documentation.

The Streamlit interface owner is still to be confirmed.

## AI assistance and contributions

ChatGPT assisted with generating and explaining costs.py, example.py
and test_costs.py, preparing this README, and guiding testing and GitHub use.

Jordi ran the cost example and all nine tests locally, and uploaded
the cost files to the shared repository.

AI assistance is acknowledged in the generated Python files and listed
in AI_LOG.csv (date, team member, tool, purpose and files). Each team member
adds their own entries. The shared project tracker contains the contribution
matrix.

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
