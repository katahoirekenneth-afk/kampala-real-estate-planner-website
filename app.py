"""City property planner: Kampala first, Toronto as a second market.

Run:  pip install -r requirements.txt
      streamlit run app.py
"""
from datetime import date

import numpy as np
import pandas as pd
import plotly.express as px
import requests
import streamlit as st

CITIES = {
    "Kampala": {"currency": "UGX", "price": 450_000_000, "rent": 2_500_000,
                "works": 20_000_000, "fixed": 1_500_000},
    "Toronto": {"currency": "CAD", "price": 900_000, "rent": 3_500,
                "works": 20_000, "fixed": 9_000},
}
LISTING_COLUMNS = ["city", "area", "kind", "price", "size_m2", "listed_on", "source"]
OPTIONAL_COLUMNS = ["currency", "property_type", "bedrooms"]
MIN_LISTINGS = 5  # fewer than this is too thin to rely on
SQM_PER_DECIMAL = 40.4686  # Ugandan plots are sold in decimals (1/100 acre)

# Uganda rules for July 2026 to June 2027. Review every July, after the budget.
RENT_TAX_FREE = 2_820_000    # yearly rent an individual earns before rental tax
INDIVIDUAL_RENT_TAX = 0.12   # on gross rent above that, with no expenses deducted
COMPANY_RENT_TAX = 0.30      # on rent less expenses...
COMPANY_EXPENSE_CAP = 0.50   # ...but expenses count only up to half of rent
KCCA_RATE = 0.06             # property rates, on KCCA's rateable value
OWNERS = {"Individual": "individual", "Company": "company", "Leave tax out": "none"}


# ---------- Calculations (no Streamlit here, so they are easy to test) ----------
def monthly_payment(principal, annual_rate, years):
    """Level monthly payment on an amortising loan."""
    n = int(years * 12)
    if principal <= 0 or n == 0:
        return 0.0
    r = annual_rate / 12
    return principal / n if r == 0 else principal * r / (1 - (1 + r) ** -n)


def loan_balance(principal, annual_rate, years, months_paid):
    if principal <= 0 or months_paid >= years * 12:
        return 0.0
    r, pay = annual_rate / 12, monthly_payment(principal, annual_rate, years)
    if r == 0:
        return principal - pay * months_paid
    growth = (1 + r) ** months_paid
    return principal * growth - pay * (growth - 1) / r


def rental_tax(collected, costs, interest, owner):
    """Yearly Ugandan tax on rent. Company losses are not carried forward."""
    if owner == "individual":
        return INDIVIDUAL_RENT_TAX * max(collected - RENT_TAX_FREE, 0)
    if owner == "company":
        allowed = min(costs + interest, COMPANY_EXPENSE_CAP * collected)
        return COMPANY_RENT_TAX * (collected - allowed)
    return 0.0


def analyse_deal(price, buying_cost, works, rent, occupancy, running, fixed,
                 loan_share, loan_rate, loan_years, hold, rent_growth,
                 price_growth, selling_cost, discount, owner="none", rates=0.0):
    """Rates are fractions. rent is monthly; fixed and rates (KCCA) are yearly costs."""
    outlay = price * (1 + buying_cost) + works
    loan = price * loan_share
    cash_in = outlay - loan
    debt_year = 12 * monthly_payment(loan, loan_rate, loan_years)
    fixed = fixed + rates

    def year(y, occ):
        """(rent collected, income after costs, tax) in year y."""
        # Costs are assumed to rise at the same pace as rent. The tax-free amount is not.
        grow = (1 + rent_growth) ** (y - 1)
        got = rent * 12 * occ * grow
        costs = got * running + fixed * grow
        repaid = (loan_balance(loan, loan_rate, loan_years, (y - 1) * 12)
                  - loan_balance(loan, loan_rate, loan_years, y * 12))
        interest = debt_year - repaid if y <= loan_years else 0
        return got, got - costs, rental_tax(got, costs, interest, owner)

    flows = [-cash_in]
    for y in range(1, hold + 1):
        _, before_tax, tax = year(y, occupancy)
        flows.append(before_tax - tax - (debt_year if y <= loan_years else 0))
    sale = price * (1 + price_growth) ** hold * (1 - selling_cost)
    flows[-1] += sale - loan_balance(loan, loan_rate, loan_years, hold * 12)

    def cash_flow(occ):
        _, before_tax, tax = year(1, occ)
        return before_tax - tax - debt_year

    # Tax has a threshold and a cap, so find the break-even by bisection.
    if cash_flow(1) < 0:
        break_even = None  # loses money even when always let
    else:
        low, high = 0.0, 1.0
        for _ in range(50):
            mid = (low + high) / 2
            low, high = (low, mid) if cash_flow(mid) >= 0 else (mid, high)
        break_even = high

    _, before_tax, tax = year(1, occupancy)
    net = before_tax - tax
    return {
        "outlay": outlay, "cash_in": cash_in, "tax": tax, "net": net,
        "debt_year": debt_year,
        "gross_yield": rent * 12 / price,
        "net_yield": net / outlay,
        "cash_flow": net - debt_year,
        "cash_return": (net - debt_year) / cash_in if cash_in > 0 else None,
        "payback": outlay / net if net > 0 else None,
        "break_even": break_even,
        "npv": sum(f / (1 + discount) ** t for t, f in enumerate(flows)),
        "flows": flows,
    }


def stress_test(deal):
    """Re-run one deal (analyse_deal's arguments as a dict) on worse assumptions."""
    cases = {
        "Your inputs": {},
        "Rent 20% lower": {"rent": deal["rent"] * 0.8},
        "Empty 3 more months a year": {"occupancy": max(deal["occupancy"] - 0.25, 0)},
        "Price never rises": {"price_growth": min(deal["price_growth"], 0)},
        "Works cost 50% more": {"works": deal["works"] * 1.5},
    }
    if deal["loan_share"] > 0:
        cases["Loan rate 5 points higher"] = {"loan_rate": deal["loan_rate"] + 0.05}
    cases["All of these together"] = {k: v for c in cases.values() for k, v in c.items()}
    rows = []
    for name, change in cases.items():
        r = analyse_deal(**{**deal, **change})
        rows.append({"Case": name, "Yearly cash flow": r["cash_flow"],
                     "Net yield %": r["net_yield"] * 100, "Net present value": r["npv"]})
    return pd.DataFrame(rows)


def parse_dates(col):
    """ISO dates first, then day-first (03/04/2026 is 3 April, as written in Uganda)."""
    text = col.astype(str).str.strip()
    iso = pd.to_datetime(text, format="%Y-%m-%d", errors="coerce")
    return iso.fillna(pd.to_datetime(text, format="mixed", dayfirst=True, errors="coerce"))


def check_columns(raw):
    df = raw.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    missing = [c for c in LISTING_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError("Missing columns: " + ", ".join(missing))
    return df


def clean_listings(raw, local="UGX", per_usd=None):
    """Return (valid rows priced in local currency, number rejected, number of repeats).

    A row needs size_m2 or bedrooms, because many Kampala listings give no floor area.
    OPTIONAL_COLUMNS may be missing. A blank currency means local.
    USD rows are rejected unless per_usd is given, so currencies never mix.
    """
    df = check_columns(raw)
    for c in OPTIONAL_COLUMNS:
        if c not in df.columns:
            df[c] = ""
        df[c] = df[c].fillna("").astype(str).str.strip()
    df["currency"] = df["currency"].str.upper().replace("", local)
    df["property_type"] = df["property_type"].str.capitalize().replace("", "Not stated")
    df["area"] = df["area"].fillna("")
    for c in ("price", "size_m2", "bedrooms"):
        df[c] = pd.to_numeric(df[c].astype(str).str.replace(",", ""), errors="coerce")
    df["kind"] = df["kind"].astype(str).str.strip().str.lower()
    for c in ("area", "city"):
        df[c] = df[c].astype(str).str.strip().str.title()
    df["listed_on"] = parse_dates(df["listed_on"])
    df["price"] *= df["currency"].map({local: 1.0, "USD": per_usd or np.nan})
    ok = ((df["price"] > 0) & ((df["size_m2"] > 0) | (df["bedrooms"] > 0)) & df["kind"].isin(["sale", "rent"])
          & df["listed_on"].notna() & (df["area"] != ""))
    good = df[ok].drop_duplicates()
    repeats = int(ok.sum()) - len(good)
    good = good.copy()
    good["per_m2"] = good["price"] / good["size_m2"].where(good["size_m2"] > 0)
    return good, int((~ok).sum()), repeats


def compare_areas(df, by="m²"):
    """Medians per area: per m², or per home when by is "home"."""
    value = "per_m2" if by == "m²" else "price"
    rows = []
    for area, g in df.groupby("area"):
        sale, rent = g[g["kind"] == "sale"], g[g["kind"] == "rent"]
        s, r = sale[value].median(), rent[value].median()
        rows.append({
            "Area": area,
            f"Sale price per {by}": s, f"Monthly rent per {by}": r,
            "Gross yield %": r * 12 / s * 100 if s and r else np.nan,
            "Sale listings": len(sale), "Rent listings": len(rent),
            "Newest listing": g["listed_on"].max().date(),
            "Evidence": "OK" if min(len(sale), len(rent)) >= MIN_LISTINGS else "Too thin",
        })
    return pd.DataFrame(rows)


# Public servers, tried in turn: each one is often busy.
OVERPASS_SERVERS = ["https://overpass-api.de/api/interpreter",
                    "https://overpass.private.coffee/api/interpreter",
                    "https://overpass.kumi.systems/api/interpreter"]
OVERPASS = """
[out:json][timeout:60];
area["name"="Kampala"]["boundary"="administrative"]->.a;
(
  nwr["abandoned:building"](area.a);
  nwr["building"]["abandoned"="yes"](area.a);
  nwr["disused:building"](area.a);
  nwr["building"]["disused"="yes"](area.a);
  nwr["building"="ruins"](area.a);
  nwr["ruins"="yes"](area.a);
);
out center tags;
"""


def classify(tags):
    if tags.get("ruins") == "yes" or tags.get("building") == "ruins":
        return "Ruin"
    if tags.get("abandoned") == "yes" or "abandoned:building" in tags:
        return "Abandoned"
    return "Disused"


def parse_buildings(data):
    rows = []
    for el in data.get("elements", []):
        tags, centre = el.get("tags", {}), el.get("center", {})
        kind, ref = el.get("type"), el.get("id")
        rows.append({
            "status_in_osm": classify(tags),
            "name": tags.get("name", ""),
            "street": tags.get("addr:street", ""),
            "lat": el.get("lat", centre.get("lat")),
            "lon": el.get("lon", centre.get("lon")),
            "osm_link": f"https://www.openstreetmap.org/{kind}/{ref}",
            "field_check": "Not checked",
        })
    return pd.DataFrame(rows)


@st.cache_data(ttl=24 * 3600, show_spinner="Asking OpenStreetMap...")
def fetch_buildings():
    for url in OVERPASS_SERVERS:
        try:
            r = requests.post(url, data={"data": OVERPASS}, timeout=75,
                              headers={"User-Agent": "city-property-planner/0.1"})
            r.raise_for_status()
            data = r.json()
            if "error" in data.get("remark", "").lower():
                raise ValueError(data["remark"])
            return parse_buildings(data)
        except (requests.RequestException, ValueError) as err:
            last = err
    raise last


# ---------- Screens ----------
def deal_tab(city):
    c = CITIES[city]
    cur = c["currency"]
    st.caption("Starting values are placeholders, not market data. Replace every one "
               "with figures from the actual deal.")
    a, b, d = st.columns(3)
    k = lambda name: f"{city}_{name}"  # keep each city's inputs separate
    with a:
        st.markdown("**Buying**")
        price = st.number_input(f"Price ({cur})", 1, value=c["price"], key=k("price"))
        buying = st.number_input("Taxes and fees, % of price", 0.0, 50.0, 5.0, key=k("buy"),
                                 help="In Uganda this includes 1.5% stamp duty on the transfer. "
                                 "Add lawyer, surveyor, valuer and agent fees."
                                 if city == "Kampala" else None)
        works = st.number_input(f"Repairs and works ({cur})", 0, value=c["works"], key=k("works"))
    with b:
        st.markdown("**Renting**")
        rent = st.number_input(f"Monthly rent ({cur})", 0, value=c["rent"], key=k("rent"))
        occ = st.slider("Share of year occupied, %", 0, 100, 85, key=k("occ"))
        running = st.slider("Running costs, % of rent collected", 0, 80, 20, key=k("run"))
        fixed = st.number_input(f"Fixed yearly costs ({cur})", 0, value=c["fixed"], key=k("fix"),
                                help="Insurance, security, ground rent. Leave out KCCA property "
                                "rates and rental tax: they are added below."
                                if city == "Kampala" else None)
    with d:
        st.markdown("**Loan**")
        share = st.slider("Loan, % of price", 0, 90, 0, key=k("ltv"))
        rate = st.number_input("Loan interest, % a year", 0.0, 60.0, 15.0, key=k("rate"))
        years = st.number_input("Loan length, years", 1, 40, 15, key=k("yrs"))
    with st.expander("Long-term assumptions"):
        e, f = st.columns(2)
        hold = e.slider("Years held", 1, 30, 10, key=k("hold"))
        disc = e.number_input("Return you require, % a year", 0.0, 60.0, 14.0, key=k("disc"))
        sell = e.number_input("Selling costs, %", 0.0, 30.0, 5.0, key=k("sell"))
        rg = f.number_input("Rent growth, % a year", -20.0, 30.0, 4.0, key=k("rg"))
        pg = f.number_input("Price growth, % a year", -20.0, 30.0, 4.0, key=k("pg"))

    owner, rates = "none", 0.0
    if city == "Kampala":
        with st.expander("Uganda tax and KCCA property rates", expanded=True):
            g, h = st.columns(2)
            owner = OWNERS[g.radio("Who will own it?", list(OWNERS), horizontal=True, key=k("own"))]
            g.caption("Individual: 12% of gross rent above UGX 2.82m a year, with no expenses "
                      "deducted. Company: 30% of rent after expenses, which count only up to "
                      "half of rent.")
            rateable = h.slider("KCCA rateable value, % of a full year's rent", 0, 100, 76,
                                key=k("rateable"),
                                help="Replace with the figure on KCCA's valuation list. 76% is a "
                                "press figure used as a starting point.")
            rates = KCCA_RATE * rateable / 100 * rent * 12
            h.caption(f"Property rates at 6%: about UGX {rates:,.0f} a year. Some low-value "
                      "property may qualify for less, so ask KCCA.")

    deal = dict(price=price, buying_cost=buying / 100, works=works, rent=rent,
                occupancy=occ / 100, running=running / 100, fixed=fixed,
                loan_share=share / 100, loan_rate=rate / 100, loan_years=years, hold=hold,
                rent_growth=rg / 100, price_growth=pg / 100, selling_cost=sell / 100,
                discount=disc / 100, owner=owner, rates=rates)
    r = analyse_deal(**deal)
    st.divider()
    pct = lambda v: "n/a" if v is None else f"{v:.1%}"
    m = st.columns(4)
    m[0].metric("Net yield", pct(r["net_yield"]), help="Income after costs and rental "
                "tax, before loan payments, divided by price, fees and works.")
    m[1].metric(f"Yearly cash flow ({cur})", f"{r['cash_flow']:,.0f}")
    m[2].metric("Payback from rent", "Never" if r["payback"] is None else f"{r['payback']:.0f} years",
                help="Ignores loan payments and rent growth.")
    m[3].metric("Occupancy to break even",
                "Not reachable" if r["break_even"] is None else pct(r["break_even"]))
    m = st.columns(4)
    m[0].metric("Gross yield", pct(r["gross_yield"]), help="Full rent divided by price, before "
                "any costs. The figure sellers usually quote.")
    m[1].metric(f"Cash needed ({cur})", f"{r['cash_in']:,.0f}")
    m[2].metric("Cash return, year 1", pct(r["cash_return"]))
    m[3].metric(f"Net present value ({cur})", f"{r['npv']:,.0f}")
    if r["cash_flow"] < 0:
        st.warning("On these inputs the property costs you money each year.")
    if r["npv"] < 0:
        st.warning(f"On these inputs the deal falls short of your required {disc:g}% a year.")
    if city == "Kampala" and owner != "none":
        st.write(f"Rental tax in year 1: **UGX {r['tax']:,.0f}**, already taken off the figures above.")

    st.markdown("**What if it goes worse than planned?**")
    st.dataframe(stress_test(deal).round({"Yearly cash flow": 0, "Net present value": 0}),
                 hide_index=True, column_config={
        "Yearly cash flow": st.column_config.NumberColumn(f"Yearly cash flow ({cur})", format="localized"),
        "Net yield %": st.column_config.NumberColumn(format="%.1f"),
        "Net present value": st.column_config.NumberColumn(f"Net present value ({cur})", format="localized")})
    left_out = ("Tax on any gain when you sell is left out." if city == "Kampala"
                else "Income tax and tax on any gain when you sell are left out.")
    st.caption(f"An estimate from your own inputs. {left_out} Not a valuation or financial advice.")


def add_listing_form(city):
    """Type listings in one at a time. They stay in this browser session only."""
    typed = st.session_state.setdefault("typed_listings", [])
    local = CITIES[city]["currency"]
    with st.expander("Add listings one at a time"):
        with st.form("add_listing"):
            a, b, c = st.columns(3)
            area = a.text_input("Area", placeholder="Ntinda")
            kind = b.selectbox("For sale or rent", ["sale", "rent"])
            ptype = c.selectbox("Property type", ["House", "Flat", "Land", "Commercial"])
            price = a.number_input("Price (monthly if rent)", 0, value=0)
            currency = b.selectbox("Currency", [local] + ["USD"] * (city == "Kampala"))
            listed = c.date_input("Date listed, or date you saw it", format="DD/MM/YYYY")
            beds = a.number_input("Bedrooms (0 if not stated)", 0, value=0)
            size = b.number_input("Size in m² (0 if not stated)", 0.0, value=0.0,
                                  help="Floor area for a house or flat. Plot area for land.")
            source = c.text_input("Source", placeholder="Link or listing code")
            if st.form_submit_button("Add listing"):
                if not area.strip() or price <= 0 or (beds == 0 and size <= 0):
                    st.error("Not added. Enter the area, the price, and bedrooms or size.")
                else:
                    typed.append({"city": city, "area": area.strip(), "kind": kind, "price": price,
                                  "size_m2": size or None, "listed_on": listed.isoformat(),
                                  "source": source.strip(), "currency": currency,
                                  "property_type": ptype, "bedrooms": beds or None})
                    st.success(f"Added. {len(typed)} typed in so far.")
        st.caption("Do not enter sellers' names or phone numbers.")
        if typed and st.button("Remove the last one"):
            typed.pop()
            st.rerun()
    return typed


def areas_tab(city):
    st.write("Upload listings you have collected. `kind` is `sale` or `rent`; rent is monthly. "
             "Dates like 03/04/2026 are read day first.")
    local = CITIES[city]["currency"]
    per_usd = None
    if city == "Kampala":
        a, b = st.columns(2)
        per_usd = a.number_input("UGX for 1 US dollar (0 skips dollar listings)", 0, value=0,
                                 help="Many Kampala listings are in dollars. Enter today's rate, and "
                                 "put USD in the currency column of those rows.")
        dec = b.number_input("Convert a plot size: decimals to m²", 0.0, value=12.5)
        b.caption(f"{dec:g} decimals = {dec * SQM_PER_DECIMAL:,.0f} m²")
    template = pd.DataFrame(columns=LISTING_COLUMNS + OPTIONAL_COLUMNS).to_csv(index=False)
    st.download_button("Download blank CSV", template, "listings.csv", "text/csv")
    up = st.file_uploader("Listings CSV", type="csv")
    typed = add_listing_form(city)
    if up is None and not typed:
        st.info("No listings yet, so there is nothing to compare.")
        return
    try:
        parts = [check_columns(pd.read_csv(up))] if up is not None else []
        if typed:
            parts.append(pd.DataFrame(typed))
        raw = pd.concat(parts, ignore_index=True)
        df, rejected, repeats = clean_listings(raw, local, per_usd)
    except (ValueError, UnicodeDecodeError) as err:
        st.error(f"Could not read that file. {err}")
        return
    if typed:
        st.download_button("Save all listings to a file", raw.to_csv(index=False),
                           f"listings_{date.today()}.csv", "text/csv", type="primary")
        st.caption("Typed listings are lost when you close the page. Save the file, then upload "
                   "it next time to carry on.")
    if rejected:
        st.warning(f"{rejected} rows skipped: bad price, date, kind, no size or bedrooms, area or currency"
                   + (" (or dollar rows with no exchange rate)." if city == "Kampala" else "."))
    if repeats:
        st.info(f"{repeats} repeated rows ignored.")
    df = df[df["city"] == city]
    if df.empty:
        st.info(f"No valid {city} listings in this file.")
        return
    st.markdown("**Comparison**")
    kinds = sorted(df["property_type"].unique())
    if len(kinds) > 1:
        pick = st.selectbox("Show property type", ["All (mixed)"] + kinds)
        if pick == "All (mixed)":
            st.warning("Land, houses and flats have very different prices per m². "
                       "Pick one type for a fair comparison.")
        else:
            df = df[df["property_type"] == pick]
    basis = st.radio("Compare by", ["Bedrooms", "Size in m²"], horizontal=True,
                     help="Most Kampala listings give bedrooms but no floor area.")
    if basis == "Bedrooms":
        by, df = "home", df[df["bedrooms"] > 0]
        if not df.empty:
            counts = df["bedrooms"].value_counts()
            options = sorted(counts.index)
            n = st.selectbox("Bedrooms", options, index=options.index(counts.idxmax()),
                             format_func=lambda x: f"{x:g} ({counts[x]} listings)")
            df = df[df["bedrooms"] == n]
    else:
        by, df = "m²", df[df["per_m2"].notna()]
    if df.empty:
        st.info("None of these listings give that detail. Try the other way of comparing.")
        return
    table = compare_areas(df, by)
    number = lambda f: st.column_config.NumberColumn(format=f)
    st.dataframe(table, hide_index=True, column_config={
        f"Sale price per {by}": number("localized"),
        f"Monthly rent per {by}": number("localized"),
        "Gross yield %": number("%.1f")})
    st.caption(f"Medians of asking prices in {local}, not sale prices. Under {MIN_LISTINGS} listings "
               "of either kind is marked too thin.")
    chart = table.dropna(subset=["Gross yield %"])
    if not chart.empty:
        st.plotly_chart(px.bar(chart, x="Gross yield %", y="Area", orientation="h"))


def leads_map(pts):
    # Plotly does not centre maps on their points: without this it shows 0,0 in the ocean.
    middle = {c: (pts[c].min() + pts[c].max()) / 2 for c in ("lat", "lon")}
    fig = px.scatter_map(pts, lat="lat", lon="lon", color="status_in_osm", hover_name="name",
                         center=middle, zoom=11, height=450)
    fig.update_traces(marker_size=14)
    fig.update_layout(map_style="open-street-map", margin=dict(l=0, r=0, t=0, b=0),
                      legend=dict(title="", orientation="h", y=1, yanchor="bottom"))
    return fig


def buildings_tab(city):
    if city != "Kampala":
        st.info("This search covers Kampala only for now.")
        return
    st.write("Buildings that OpenStreetMap volunteers tagged as abandoned, disused or ruined. "
             "Treat them as leads to visit, not proof that a building is empty or for sale.")
    if st.button("Search Kampala"):
        st.session_state["search"] = True
    if not st.session_state.get("search"):
        return
    try:
        df = fetch_buildings()
    except (requests.RequestException, ValueError) as err:
        st.session_state["search"] = False
        st.error(f"The search failed, so this is not a zero result. Try again later. ({err})")
        return
    if df.empty:
        st.info("The search worked, but no buildings carry these tags.")
        return
    st.success(f"{len(df)} leads found.")
    pts = df.dropna(subset=["lat", "lon"])
    if not pts.empty:
        st.plotly_chart(leads_map(pts))
    st.dataframe(df, hide_index=True, column_config={"osm_link": st.column_config.LinkColumn()})
    st.download_button("Download leads", df.to_csv(index=False),
                       f"kampala_leads_{date.today()}.csv", "text/csv")
    st.caption("Data © OpenStreetMap contributors")


CHECKS = {
    "Any plot": [
        "Search the title at the Ministry of Lands yourself, or through your own lawyer. "
        "Do not rely on a copy from the seller.",
        "Check that the name on the title matches the seller's ID.",
        "Look for mortgages and caveats registered against the title.",
        "Visit the plot. Ask neighbours and local leaders who owns it and who lives on it.",
        "Have a registered surveyor confirm the boundaries on the ground match the title.",
        "Ask KCCA about planning permission and unpaid property rates.",
        "Pay through a traceable route, only after your lawyer has approved the agreement."],
    "Mailo": [
        "Find out whether anyone holds a kibanja (occupancy) on the land. These rights are often "
        "not on the title, so a title search alone can miss them.",
        "Get any occupants' position settled in writing before you pay."],
    "Kibanja": [
        "You are buying a right to occupy, not the title.",
        "Get the registered landowner's written consent first. Without it the sale is not lawful."],
    "Leasehold": [
        "Check how many years are left. A short lease is worth less and is harder to borrow against.",
        "Read the ground rent, building conditions and renewal terms.",
        "Ask whether the landlord must consent to the transfer."],
    "Freehold": ["Confirm it is really freehold on the title, not a lease described as freehold."],
}


def checks_tab(city):
    if city != "Kampala":
        st.info("The buying checklist covers Uganda only.")
        return
    st.write("Land fraud and unrecorded occupants can cost you more than a bad yield. "
             "Work through this before paying anything.")
    a, b = st.columns(2)
    tenure = a.selectbox("How is the land held?", ["Mailo", "Kibanja", "Leasehold", "Freehold"])
    citizen = b.radio("Is the buyer a Ugandan citizen?", ["Yes", "No"], horizontal=True)
    if citizen == "No":
        if tenure == "Leasehold":
            st.info("Non-citizens can lease land for up to 99 years. Leases of five years or more "
                    "must be registered. A company controlled by non-citizens counts as one.")
        else:
            st.error("Non-citizens can hold land in Uganda only on a lease of up to 99 years, "
                     f"so {tenure.lower()} is not open to this buyer. See a land lawyer.")
    items = CHECKS["Any plot"] + CHECKS[tenure]
    done = sum([st.checkbox(t, key=f"check_{t}") for t in items])
    st.progress(done / len(items), f"{done} of {len(items)} done")
    st.caption("A general guide, not legal advice. Ticks are lost when you close the page.")


def sandbox_tab():
    st.warning("Illustration only. The starting score, weights and Rubik index are invented, "
               "so do not use this to choose or price property.")
    a, b = st.columns(2)
    rubik = a.slider("Rubik index", 1.0, 5.0, 2.5, 0.1)
    horizon = a.slider("Years", 5, 30, 15)
    raw = {"Transport": (b.slider("Transport", 0, 100, 35), 1.2),
           "Commercial": (b.slider("Commercial", 0, 100, 30), 1.5),
           "Utilities": (b.slider("Utilities", 0, 100, 20), 1.3),
           "Social": (b.slider("Social", 0, 100, 15), 1.0)}
    total = sum(v for v, _ in raw.values())
    if total == 0:
        st.info("Set at least one allocation above zero.")
        return
    b.caption("Scaled to 100%: " + ", ".join(f"{n} {v / total:.0%}" for n, (v, _) in raw.items()))
    weight = sum(v * w for v, w in raw.values()) / total
    yrs = np.arange(horizon + 1)
    score = np.minimum(45 * np.exp(0.025 * rubik * weight * yrs / 10), 100)
    st.plotly_chart(px.line(pd.DataFrame({"Year": yrs, "Illustrative score": score}),
                            x="Year", y="Illustrative score"))


def main():
    st.set_page_config(page_title="City Property Planner", layout="wide")
    st.title("City Property Planner")
    city = st.radio("City", list(CITIES), horizontal=True)
    tabs = st.tabs(["Deal check", "Compare areas", "Buying checklist", "Building leads",
                    "Scenario sandbox"])
    with tabs[0]:
        deal_tab(city)
    with tabs[1]:
        areas_tab(city)
    with tabs[2]:
        checks_tab(city)
    with tabs[3]:
        buildings_tab(city)
    with tabs[4]:
        sandbox_tab()


if __name__ == "__main__":
    main()
