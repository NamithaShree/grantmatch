# GrantMatch (MVP)

**Startup Vision → Indian Government Funding Scheme Discovery**

GrantMatch helps startup founders describe their vision, sector, stage, and location in plain English, then evaluates deterministic eligibility rules and keyword relevance against curated Indian Central and Karnataka government funding schemes.

## Features
- **Vision Matcher:** Describe your startup idea in plain language (with optional Sector, Stage, State, DPIIT, and Grants-only filters).
- **Snapshot Cards (Not Bare Links):** Each match displays a concise original summary, funding range, support type, application window, `Last Verified` date, eligibility reasons/missing criteria, document checklist, and direct official portal link.
- **All Schemes Directory:** Searchable directory of 16 curated Indian Central and Karnataka startup schemes (SISFS, NIDHI-PRAYAS, MeitY TIDE 2.0, SAMRIDH, IndiaAI, BIRAC BIG, Karnataka Elevate, iDEX, CGSS, RKVY-RAFTAAR, etc.).
- **Admin & Source Licence Log:** Built-in official source register tracking `.gov.in` domains, licence/open-data terms, and verification dates, plus a form to add new schemes.

## Quick Start (Zero External Dependencies)
Requires Python 3.12+ (uses built-in `http.server` and `sqlite3`).

```bash
python3 app.py
```

Then open: `http://127.0.0.1:8090`

## Run Tests
```bash
python3 -m unittest discover -s tests -v
```

## Disclaimer
GrantMatch is an informational decision-support tool. It does not represent any government agency, guarantee funding or eligibility, or submit applications on behalf of founders. Always verify final guidelines on the linked official portal.

