# B1 Inspection Notes & Metric Availability (`FY26_Q1` & `FY26_Q4`)

## Metric Availability Table

| Company | Metric (fixed name) | Source file | Page | Method | Basis | Period type |
|---|---|---|---|---|---|---|
| `infosys` | `revenue_growth_cc_yoy` | `fact_sheet.pdf` | 1 | `pdfplumber` table / text | `consolidated_cc` | `quarter` |
| `infosys` | `operating_margin` | `fact_sheet.pdf` | 3 | `pdfplumber` table | `consolidated` | `quarter` |
| `infosys` | `attrition_ltm` | `fact_sheet.pdf` | 2 | PyMuPDF word-row parse | `consolidated` | `quarter` |
| `infosys` | `free_cash_flow` | `fact_sheet.pdf` | 2 | PyMuPDF word-row parse | `consolidated` | `quarter` |
| `asian_paints` | `revenue_growth_yoy` | `results.pdf` | 9 | derived from line items | `consolidated` | `quarter` |
| `asian_paints` | `pbdit_margin` | `results.pdf` | 9 | derived, definition noted | `consolidated` | `quarter` |
| `asian_paints` | `volume_growth` | `n/a` | `n/a` | not in filings (transcript only) | `n/a` | `n/a` |

## Q4 & Basis Findings (for Claim Checker Logic)

1. **Does the Q4 Infosys Fact Sheet show full-year growth and margin?**
   - **Yes.** `data/infosys/FY26_Q4/fact_sheet.pdf` (6 pages) explicitly reports both Q4 and full-year (`FY`) figures: Page 1 KPI cards show `3.1% FY` (`4.1% Q4`) YoY CC revenue growth, `20.3% FY Reported` / `21.0% FY Adjusted` (`20.9% Q4`) operating margin, and `$3.7 Bn FY` (`$0.8 Bn Q4`) FCF. Pages 4 and 6 provide the full-year Consolidated Statement of Comprehensive Income (`Year Ended Mar 31, 2026`) in USD millions and INR crores.
2. **Does the Q4 Asian Paints results PDF give full-year figures, or only the quarter?**
   - **Both quarter and full-year.** `data/asian_paints/FY26_Q4/results.pdf` includes both `Quarter Ended 31.03.2026` (`31.12.2025`, `31.03.2025`) and `Year Ended 31.03.2026` (`31.03.2025`) columns on Page 6 (Standalone) and Page 16 (Consolidated), along with full-year Balance Sheet and Cash Flow statements.
3. **For each company, which basis does management talk about: consolidated or standalone?**
   - **Infosys**: Exclusively **Consolidated** (IFRS), with revenue growth and guidance quoted in **Constant Currency (CC)**.
   - **Asian Paints**: Management cites both Standalone and Consolidated figures on calls (e.g., Q1 FY26 transcript p.17–18 notes 19.4% standalone vs. 18.2% consolidated PBDIT margin), and the 18–20% PBDIT margin guidance aligns with **Consolidated** financials (`18.18%` derived from Page 9 consolidated P&L). Our facts pipeline extracts Asian Paints **Consolidated**.

---

## Raw PDF Layout Notes (`FY26_Q1`)

### Infosys — `data/infosys/FY26_Q1/fact_sheet.pdf` (3 pages)
- **Page 1** (`11` `pdfplumber` tables): Headline KPI cards (`3.8% YoY CC Growth`, `20.8% Operating Margin`, `$884 Mn Free Cash Flow`) and `Revenues by Client Geography` (`Total` row: `Reported 4.8`, `CC 3.8`). Note: stale header line `"Second Quarter, Fiscal 2023"` appears above `"First Quarter, Fiscal 2026"` — anchor on the current quarter label/date.
- **Page 2** (`0` `pdfplumber` tables): `pdfplumber` produces spaced-out text (`V o lu n t a r y A t t r it io n %`), and raw PyMuPDF `get_text()` places numbers before row labels in stream order. Grouping PyMuPDF `get_text("words")` by horizontal `y0` coordinate reconstructs clean rows:
  - `Voluntary Attrition % (LTM - IT Services)`: `14.4%` (`Jun 30, 2025`)
  - `Free cash flow (1)` (In US $ million): `884` (`Jun 30, 2025`)
- **Page 3** (`2` `pdfplumber` tables): Clean consolidated P&L tables in USD millions (Table 1) and INR crores (Table 2). `Operating Margin %` = `20.8` (`Jun 30, 2025`). Multi-digit decimals occasionally contain spaces (`'4 .8'`, `'1 ,028'`) that need normalization.

### Asian Paints — `data/asian_paints/FY26_Q1/results.pdf` (10 pages)
- **Page 4**: Audited Standalone Financial Results (`₹ in Crores`).
- **Page 9**: Unaudited Consolidated Financial Results (`₹ in Crores`). `pdfplumber` returns 1 table whose cells group multiple sub-rows separated by `\n`; splitting paired cells on `\n` aligns labels and values cleanly.
- **Verified FY26 Q1 Consolidated figures (Page 9)**:
  - `Revenue from operations`: `8,938.55` Cr (`30.06.2025`) vs `8,969.73` Cr (`30.06.2024`) -> derived `revenue_growth_yoy = -0.35%`.
  - `Other income`: `192.79` Cr; `Finance costs`: `44.50` Cr; `Depreciation and amortisation`: `300.87` Cr; `Profit before share of profit in associates and exceptional items`: `1,472.39` Cr; `Exceptional items`: `0.00`.
  - Derived `PBDIT = 1,472.39 - 192.79 + 44.50 + 300.87 = 1,624.97` Cr -> `pbdit_margin = 1,624.97 / 8,938.55 = 18.18%` (matches `18.2%` stated by MD & CEO Amit Syngle on the Q1 call, p.17–18).
