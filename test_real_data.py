"""Integration checks for real listings, ML predictions, transport joins and Streamlit UI.

Developed by the team with coding assistance from ChatGPT (2026-11-28, 2026-11-30) and Claude (2026-12-01, 2026-12-10).
Details per change in AI_LOG.csv.
"""
import unittest
from functools import partial
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import numpy as np
import pandas as pd
from real_data import BASE, load_listings, predict_rents, load_transport

class IntegrationTests(unittest.TestCase):
    def test_real_snapshot_and_notebook_prediction_units(self):
        listings = load_listings()
        csv = pd.read_csv(BASE / 'data/flatfox_zurich.csv')
        self.assertEqual(set(listings.id), set(csv.id))
        result, meta = predict_rents(listings)
        self.assertEqual(meta['year_median'], 2012.0)
        self.assertAlmostEqual(meta['mae'], 530.0056633443955, places=5)
        self.assertTrue(np.isfinite(result.fair_rent).all())
        self.assertTrue((result.fair_rent > 0).all())
        self.assertEqual(result.model_training_listing.sum(), 942)

    def test_missing_routes_are_not_zero_and_annual_prices(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            for name in ['municipalities.csv', 'zvv_pass_prices.csv']:
                shutil.copy(BASE / name, base / name)
            monthly = load_transport(base, today='2026-11-28')
            annual = load_transport(base, annual=True, today='2026-11-28')
            self.assertTrue(monthly.pt_minutes.isna().all())
            self.assertFalse((base / 'transport.db').exists())
            self.assertTrue(np.allclose(annual.transport_monthly, annual.annual_chf / 12))
            expired = load_transport(base, today='2030-01-01')
            self.assertTrue(expired.transport_monthly.isna().all())

    def test_town_comparison_tracks_filtered_real_listings_and_missing_routes(self):
        from streamlit.testing.v1 import AppTest

        # Exercise the submitted fare snapshot within its validity period.
        with patch('real_data.load_transport', partial(load_transport, today='2026-11-30')):
            app = AppTest.from_file(str(BASE / 'app.py')).run(timeout=60)
            app.multiselect[0].set_value(['Uster', 'Dübendorf'])
            next(x for x in app.number_input if x.label == 'Annual salary including 13th salary (CHF)').set_value(83200)
            next(x for x in app.selectbox if x.label == 'Rank by').select('Total including time')
            app.run(timeout=60)
            self.assertFalse(app.exception)
            towns, ranking = [x.value for x in app.dataframe]
            self.assertEqual(set(towns.index), {'Uster', 'Dübendorf'})
            self.assertEqual(towns['Apartments'].sum(), len(ranking))
            pd.testing.assert_series_equal(towns['Total including time (CHF)'].sort_index(),
                ranking.groupby('municipality').total_cost_monthly.median().round(2),
                check_names=False)
            self.assertTrue(ranking.total_cost_monthly.is_monotonic_increasing)
            flats = ranking.set_index('id')
            self.assertAlmostEqual(flats.at[86345490, 'total_cost_monthly'], 2870)
            self.assertAlmostEqual(flats.at[86528109, 'total_cost_monthly'], 2776.6666667)
            self.assertTrue(app.get('deck_gl_json_chart'))
            self.assertTrue(app.get('vega_lite_chart'))

            # Zürich city apartments get a travel time estimated from their distance to HB.
            app.multiselect[0].set_value(['Zürich']).run(timeout=60)
            self.assertFalse(app.exception)
            self.assertTrue(app.get('deck_gl_json_chart'))
            ranked = app.dataframe[1].value.set_index('id')
            self.assertTrue((ranked.time_source == 'Estimate (distance to HB)').all())
            self.assertEqual(ranked.at[85596108, 'pt_minutes'], 28)
            app.selectbox(key='apartment_choice').select(85596108).run(timeout=60)
            self.assertTrue(app.get('vega_lite_chart'))
            # 4490 rent + 88 fare + 2 × 28 min × 20 days / 60 × CHF 40/hour.
            total = next(x for x in app.metric if x.label == 'Estimated real cost / month')
            self.assertEqual(total.value, 'CHF 5,324.67')

            # A listing labelled Zürich but far outside the city gets no estimate.
            app.selectbox(key='apartment_choice').select(86444895).run(timeout=60)
            self.assertTrue(any('route time or valid tariff is missing' in x.value for x in app.warning))
            subtotal = next(x for x in app.metric if x.label.startswith('Rent + pass / month'))
            self.assertEqual(subtotal.value, 'CHF 2,638.00')
            next(x for x in app.number_input if x.label.startswith('Annual salary')).set_value(0).run(timeout=60)
            self.assertFalse(app.exception)
            total = next(x for x in app.metric if x.label == 'Estimated real cost / month')
            self.assertEqual(total.value, 'CHF 2,638.00')
            ranked = app.dataframe[1].value.set_index('id')
            self.assertEqual(ranked.at[86444895, 'total_cost_monthly'], 2638)
            self.assertTrue(pd.isna(ranked.at[86444895, 'pt_minutes']))

    def test_streamlit_renders_and_vehicle_missing_input_is_explicit(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(BASE / 'app.py')).run(timeout=60)
        self.assertEqual(len(app.exception), 0, str(app.exception))
        mode = next(x for x in app.selectbox if x.label == 'Transport mode')
        mode.select('Car').run(timeout=60)
        self.assertEqual(len(app.exception), 0, str(app.exception))
        self.assertTrue(any('Complete all vehicle inputs' in x.value for x in app.info))
        next(x for x in app.selectbox if x.label == 'Car model and engine').select(
            'Volkswagen Golf Life 1.5 TSI 85 kW, manual (2024)').run(timeout=60)
        next(x for x in app.number_input if x.label == 'One-way route distance (km)').set_value(15).run(timeout=60)
        fuel = next(x for x in app.metric if x.label == 'Monthly driving energy cost')
        self.assertEqual(fuel.value, 'CHF 59.72')
        for control in app.number_input:
            if control.value is None:
                control.set_value(0.0)
        app.run(timeout=60)
        self.assertEqual(len(app.exception), 0, str(app.exception))
        self.assertTrue(any(x.label == 'Total including time' for x in app.metric))

    @patch('workplace.journey', return_value=(35.0, 10.0, None))
    def test_bike_route_to_hb_is_filled_in_automatically(self, journey):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(BASE / 'app.py')).run(timeout=60)
        next(x for x in app.selectbox if x.label == 'Transport mode').select('Bike').run(timeout=60)
        self.assertFalse(app.exception)
        values = {x.label: x.value for x in app.number_input}
        self.assertEqual(values['One-way route distance (km)'], 10.0)
        self.assertEqual(values['One-way route time (minutes)'], 35.0)
        # The route ends at Zürich HB and starts at the selected apartment.
        self.assertEqual(journey.call_args.args[1], (47.3779, 8.5403))

    @patch('workplace.journey')
    @patch('workplace.addresses')
    def test_workplace_changes_replace_the_previous_routes_and_fares(self, addresses, journey):
        from streamlit.testing.v1 import AppTest
        addresses.side_effect = lambda query: [(query, 47.4, 8.5 if query == 'Office A' else 8.7)]
        journey.side_effect = lambda origin, dest, mode, date: (
            (15, None, 2) if dest[1] == 8.5 else (40, None, 4))
        with patch('transport_pipeline.next_tuesday', return_value='2026-12-01'):
            app = AppTest.from_file(str(BASE / 'app.py')).run(timeout=60)
            # Compare fares only: no time value.
            next(x for x in app.number_input if x.label.startswith('Annual salary')).set_value(0).run(timeout=60)
            app.selectbox(key='apartment_choice').select(86103282).run(timeout=60)
            for workplace, expected in [('Office A', 'CHF 4,258.00'), ('Office B', 'CHF 4,341.00')]:
                app.text_input[0].set_value(workplace).run(timeout=60)
                self.assertFalse(app.exception)
                self.assertEqual(next(m.value for m in app.metric if m.label == 'Estimated real cost / month'), expected)
                self.assertEqual(len(app.dataframe[1].value), 1)
            journey.side_effect = ValueError('No connection')
            app.text_input[0].set_value('Office C').run(timeout=60)
            self.assertFalse(app.exception)
            self.assertFalse(any(m.label == 'Estimated real cost / month' for m in app.metric))
            self.assertTrue(any(m.label.startswith('Gross rent / month') for m in app.metric))

    @patch('listing_preview.requests.get')
    def test_zurich_preview_resolves_flatfox_photo_paths(self, get):
        from listing_preview import fetch_listing_preview
        from streamlit.testing.v1 import AppTest

        fetch_listing_preview.clear()
        self.addCleanup(fetch_listing_preview.clear)
        address = 'Rebgasse 8, 8004 Zürich'
        thumbnail = '/thumb/ff/cover.jpg?alias=listing_search&signature=example'
        get.return_value.json.return_value = {
            'pk': 86103282, 'public_address': address,
            'cover_image': {'url_listing_search': thumbnail}}
        app = AppTest.from_file(str(BASE / 'app.py')).run(timeout=60)
        app.selectbox(key='apartment_choice').select(86103282).run(timeout=60)
        self.assertFalse(app.exception)
        self.assertTrue(any(x.value == address for x in app.subheader))
        self.assertEqual(fetch_listing_preview(86103282)['photo'], 'https://flatfox.ch' + thumbnail)
        self.assertTrue(any(x.label == 'Estimated real cost / month' for x in app.metric))

    @patch('listing_preview.fetch_listing_preview',
           return_value={'address': 'Zugerstrasse 9, 8918 Unterlunkhofen', 'photo': None})
    def test_preview_uses_selected_apartment_and_personal_commute_inputs(self, lookup):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(BASE / 'app.py')).run(timeout=60)
        app.multiselect[0].set_value(['Unterlunkhofen'])
        next(x for x in app.number_input if x.label.startswith('Maximum gross')).set_value(1000.0)
        next(x for x in app.number_input if x.label.startswith('Annual salary')).set_value(83200)
        app.run(timeout=60)
        self.assertFalse(app.exception)
        lookup.assert_called_with(86455995)
        self.assertTrue(any(x.value == 'Zugerstrasse 9, 8918 Unterlunkhofen' for x in app.subheader))
        total_label = 'Estimated real cost / month'
        self.assertEqual(next(x.value for x in app.metric if x.label.startswith('Gross rent / month')), 'CHF 690.00')
        next(x for x in app.number_input if x.label == 'One-way commute (minutes)').set_value(30)
        next(x for x in app.number_input if x.label == 'Monthly equivalent fare (CHF)').set_value(100)
        app.run(timeout=60)
        self.assertFalse(app.exception)
        rent = load_listings().set_index('id').at[86455995, 'rent_gross']
        # Twenty return trips of one hour, valued at CHF 40 per hour.
        expected = f'CHF {rent + 100 + 800:,.2f}'
        self.assertEqual(next(x.value for x in app.metric if x.label == total_label), expected)
        self.assertEqual(next(x.value for x in app.metric if x.label == 'Total including time'), expected)

if __name__ == '__main__':
    unittest.main()
