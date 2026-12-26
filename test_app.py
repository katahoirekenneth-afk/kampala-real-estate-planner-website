"""Run: pytest"""
import pandas as pd
import pytest
import requests
from streamlit.testing.v1 import AppTest

import app

BASE = dict(price=1000, buying_cost=0, works=0, rent=10, occupancy=1, running=0, fixed=0,
            loan_share=0, loan_rate=0.1, loan_years=10, hold=5, rent_growth=0,
            price_growth=0, selling_cost=0, discount=0)


def test_loan():
    assert app.monthly_payment(100_000, 0.06, 30) == pytest.approx(599.55, abs=0.01)
    assert app.loan_balance(100_000, 0.06, 30, 0) == pytest.approx(100_000)
    assert app.loan_balance(100_000, 0.06, 30, 359) == pytest.approx(599.55 / 1.005, abs=0.01)


def test_rental_tax():
    assert app.rental_tax(2_820_000, 0, 0, "individual") == 0
    assert app.rental_tax(12_820_000, 9e6, 0, "individual") == pytest.approx(1_200_000)
    assert app.rental_tax(100, 20, 10, "company") == pytest.approx(21)   # 30% of 70
    assert app.rental_tax(100, 20, 60, "company") == pytest.approx(15)   # capped at half


def test_deal_by_hand():
    r = app.analyse_deal(**BASE)
    assert r["net_yield"] == pytest.approx(0.12)
    assert r["npv"] == pytest.approx(600)  # 5 x 120 rent, price returned


def test_company_interest_is_what_the_bank_charges():
    d = {**BASE, "rent": 100, "loan_share": 0.5, "owner": "company"}
    interest = 12 * app.monthly_payment(500, 0.1, 10) - (500 - app.loan_balance(500, 0.1, 10, 12))
    assert app.analyse_deal(**d)["tax"] == pytest.approx(0.3 * (1200 - interest))


@pytest.mark.parametrize("owner", ["none", "individual", "company"])
def test_break_even_gives_zero_cash_flow(owner):
    d = {**BASE, "price": 450e6, "rent": 5e6, "running": 0.2, "fixed": 1.5e6,
         "loan_share": 0.3, "loan_rate": 0.1, "loan_years": 15, "owner": owner, "rates": 1e6}
    be = app.analyse_deal(**d)["break_even"]
    assert 0 < be < 1
    assert app.analyse_deal(**{**d, "occupancy": be})["cash_flow"] == pytest.approx(0, abs=1)
    assert app.analyse_deal(**{**d, "loan_share": 0.9, "loan_rate": 0.3})["break_even"] is None


def listing(**kw):
    return {"city": "Kampala", "area": "Ntinda", "kind": "sale", "price": "1,000", "size_m2": 10,
            "listed_on": "2026-04-03", "source": "x", **kw}


def test_listings():
    raw = pd.DataFrame([listing(currency=""), listing(currency=""),
                        listing(listed_on="03/04/2026", source="y"),
                        listing(currency="USD", price=2), listing(currency="EUR"),
                        listing(area=None), listing(price=-1)])
    good, rejected, repeats = app.clean_listings(raw, "UGX", 3000)
    assert (len(good), rejected, repeats) == (3, 3, 1)
    assert set(good["listed_on"].dt.month) == {4}
    assert sorted(good["price"]) == [1000, 1000, 6000]
    assert app.clean_listings(raw, "UGX")[1] == 4  # no exchange rate: dollar row rejected


def test_listings_without_optional_columns():
    good, _, _ = app.clean_listings(pd.DataFrame([listing(), listing(kind="rent", price=10)]))
    t = app.compare_areas(good)
    assert t["Gross yield %"][0] == pytest.approx(12)
    assert t["Gross yield %"].dtype == float


def test_bedrooms_can_stand_in_for_size():
    raw = pd.DataFrame([listing(size_m2=None, bedrooms=3, price=2400),
                        listing(size_m2="", bedrooms="3", price=20, kind="rent"),
                        listing(size_m2=None, bedrooms=None)])
    good, rejected, _ = app.clean_listings(raw)
    assert (len(good), rejected) == (2, 1)
    assert good["per_m2"].isna().all()
    t = app.compare_areas(good, "home")
    assert (t["Sale price per home"][0], t["Gross yield %"][0]) == (2400, pytest.approx(10))


def test_typing_in_listings():
    at = AppTest.from_file("app.py", default_timeout=60).run()
    field = lambda kind, label: next(w for w in getattr(at, kind) if w.label == label)
    add = lambda: next(b for b in at.button if b.label == "Add listing").click().run()
    add()
    assert "Not added" in at.error[0].value
    field("text_input", "Area").input("Ntinda")
    field("number_input", "Price (monthly if rent)").set_value(300_000_000)
    field("number_input", "Bedrooms (0 if not stated)").set_value(3)
    add()
    assert not at.exception and not at.error
    assert any("Sale price per home" in d.value.columns for d in at.dataframe)


def test_buildings_fall_back_to_next_server(monkeypatch):
    calls = []

    class Reply:
        def raise_for_status(self): pass
        def json(self):
            return {"elements": [{"type": "way", "id": 1, "center": {"lat": 0.3, "lon": 32.5},
                                  "tags": {"building": "ruins"}}]}

    def post(url, **kw):
        calls.append(url)
        if len(calls) == 1:
            raise requests.ConnectionError("down")
        return Reply()

    monkeypatch.setattr(app.requests, "post", post)
    app.fetch_buildings.clear()
    assert app.fetch_buildings()["status_in_osm"].tolist() == ["Ruin"]
    assert len(calls) == 2
    app.fetch_buildings.clear()


def test_map_is_centred_on_the_leads():
    pts = pd.DataFrame({"lat": [0.30, 0.34], "lon": [32.55, 32.65], "name": ["", ""],
                        "status_in_osm": ["Ruin", "Disused"]})
    centre = app.leads_map(pts).layout.map.center
    assert (centre.lat, centre.lon) == pytest.approx((0.32, 32.60))


def test_every_screen_runs():
    at = AppTest.from_file("app.py", default_timeout=60).run()
    assert not at.exception
    at.radio(key="Kampala_own").set_value("Company").run()
    at.slider(key="Kampala_ltv").set_value(60).run()
    assert not at.exception
    at.radio[0].set_value("Toronto").run()
    assert not at.exception
