# Kampala Real Estate Planner

A web app for checking whether a property in Kampala, Uganda is worth buying to rent out. You enter the figures for a deal, and it works out the return after Ugandan rental tax and city property rates, then shows what happens if things go worse than planned.

**Try it:** [open the live app](https://kampala-real-estate-planner-website.streamlit.app/). If it has gone to sleep, wake it with the button on the page and give it a moment.

**Status:** early version. The app contains no market data. The prices and rents it opens with are placeholders, so replace them with figures from a real deal.

## What it does

| Tab | Purpose |
|---|---|
| **Deal check** | Works out yield, yearly cash flow, payback, break-even occupancy and net present value, with or without a loan. Includes a stress test. |
| **Compare areas** | Compares asking prices, rents and yields by area, using listings you type in or upload. |
| **Buying checklist** | Lists what to check before paying for mailo, kibanja, leasehold or freehold land, and the limits on non-citizen buyers. |
| **Building leads** | Finds buildings that OpenStreetMap volunteers have tagged as abandoned, disused or ruined. |
| **Scenario sandbox** | An illustration only. Its scores, weights and "Rubik index" are invented, so do not use it to choose or price property. |

Toronto is included as a second market for the deal check and area comparison only. Its tax is not modelled.

## Run it on your computer

You need Python 3.12 or newer (tested on 3.12).

```bash
git clone https://github.com/katahoirekenneth-afk/kampala-real-estate-planner-website.git
cd kampala-real-estate-planner-website
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

The app opens at http://localhost:8501.

## Put your own copy online

1. Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub.
2. Fork this repository, then create an app from your fork, with branch `main` and file `app.py`.
3. Choose Python 3.12 in the advanced settings.

The app needs no keys or passwords.

## Listings file

In **Compare areas** you can type listings in one at a time and save them to a file, or upload a CSV file. You can download a blank one from that tab.

| Column | Needed | What to enter |
|---|---|---|
| `city` | Yes | `Kampala` or `Toronto` |
| `area` | Yes | Neighbourhood, spelled the same way each time |
| `kind` | Yes | `sale` or `rent` |
| `price` | Yes | Full price for a sale, monthly rent for a rental |
| `size_m2` | Yes | Floor area of a home, or plot area for land, in square metres (1 decimal is about 40.47 m²). Can be blank if you give bedrooms. |
| `listed_on` | Yes | `2026-04-03` or `03/04/2026`, read day first |
| `source` | Yes | Where you found the listing. The column must exist, but cells can be blank. |
| `currency` | No | `UGX` or `USD` for Kampala. Blank means UGX. |
| `property_type` | No | For example `land`, `house` or `flat` |
| `bedrooms` | No | Number of bedrooms. Needed if there is no size, as many Kampala listings give none. |

Example, with made-up figures:

```csv
city,area,kind,price,size_m2,listed_on,source,currency,property_type,bedrooms
Kampala,Ntinda,sale,300000000,100,2026-04-03,example,UGX,flat,2
Kampala,Ntinda,rent,500,100,03/04/2026,example,USD,flat,2
```

- Dollar listings are skipped until you enter an exchange rate in the app.
- An area needs at least 5 sale and 5 rental listings, or it is marked "Too thin".
- Check a website's terms before copying its listings. Several forbid it without written permission.
- Do not commit files containing sellers' names or phone numbers. This repository is public.

## Uganda rules used

These cover July 2026 to June 2027. They are set near the top of `app.py` and need reviewing every July, after the budget.

| Rule | Value | Source |
|---|---|---|
| Rental tax, individual | 12% of gross rent above UGX 2,820,000 a year, with no expenses deducted | [PwC tax card](https://www.pwc.com/ug/en/assets/pdf/tax-datacard-2026-2027.pdf), [PwC tax summary](https://taxsummaries.pwc.com/uganda/individual/taxes-on-personal-income) |
| Rental tax, company | 30% of rent after expenses, which count only up to half of rent | [PwC tax card](https://www.pwc.com/ug/en/assets/pdf/tax-datacard-2026-2027.pdf) |
| Property rates | 6% of the rateable value set by Kampala Capital City Authority (KCCA) | [KCCA](https://ecitie2.kcca.go.ug/portal/revenue-sources-property-rates/) |
| Stamp duty on land transfer | 1.5%. Not a separate input: include it in "Taxes and fees". | [Stamp duty alert](https://globallawexperts.com/news/tax-alert-on-stamp-duty) |

## Known limits

- Tax on any gain when you sell is left out.
- The starting rateable value, 76% of a year's rent, is a press figure. Use KCCA's own valuation for a real property.
- KCCA may charge less than 6% on some low-value property. The app does not work this out.
- Costs are assumed to rise at the same pace as rent.
- Area comparisons use asking prices, not the prices people actually paid.
- Building leads are sparse: a search on 26 December 2026 found 4. A tag does not prove that a building is empty or for sale.
- Nothing is saved between visits.

## Tests

```bash
pip install pytest
pytest
```

| File | Contents |
|---|---|
| `app.py` | The whole app: calculations first, then the screens |
| `test_app.py` | Tests for the calculations, listings clean-up, building search and screens |
| `requirements.txt` | Package versions |

## Disclaimer

This app gives estimates from the figures you enter. It is not a valuation, or financial, tax or legal advice. Speak to a Ugandan tax adviser and land lawyer before you buy.

Building and map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).

## Licence

The code is under the [MIT licence](LICENSE). OpenStreetMap data has its own licence, the [ODbL](https://www.openstreetmap.org/copyright).
