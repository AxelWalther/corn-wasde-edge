"""Build the Excel workbook to run on a Bloomberg terminal: Dec corn (CBOT) daily history, 2000-2025.

Run here:   python -m src.bloomberg_template   -> data/bloomberg/bbg_dec_corn_template.xlsx
Then on the terminal: open it, Bloomberg tab -> Refresh Workbook, check the Index sheet, paste as
values, save as data/bloomberg/bbg_dec_corn_export.xlsx, and run  python -m src.ingest_bloomberg

Ticker convention: corn's root is the single letter 'C', so Bloomberg pads it with a space, and
EXPIRED contracts take a two-digit year:  'C Z05 Comdty' = Dec 2005.  Check on the terminal with
`C A Comdty CT <GO>` (contract table, show expired) before the big refresh.
"""
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "bloomberg"
TEMPLATE = OUT_DIR / "bbg_dec_corn_template.xlsx"
YEARS = range(2000, 2026)
FIELDS = ["PX_SETTLE", "PX_LAST", "PX_VOLUME", "OPEN_INT"]
# Options on the Dec future (secondary analysis S5). Separate 'IVyy' sheets so a field the terminal
# rejects cannot break the price sheets. Columns are read BY POSITION, so if FLDS shows other names
# for corn, replace the field in the header row and in the formula, keeping the order:
#   ATM call IV, ATM put IV, 25-delta call IV, 25-delta put IV   (all in vol points, e.g. 24.5)
OPT_FIELDS = ["HIST_CALL_IMP_VOL", "HIST_PUT_IMP_VOL",
              "1M_CALL_IMP_VOL_25DELTA_DFLT", "1M_PUT_IMP_VOL_25DELTA_DFLT"]
REPORT_MONTHS = ["Aug", "Sep", "Oct", "Nov"]
CONSENSUS_COLUMNS = ["year", "month", "survey_avg_bu", "survey_low_bu", "survey_high_bu",
                     "n_analysts", "survey_date", "source_or_ticker"]
BOLD = Font(bold=True)
INPUT = PatternFill("solid", fgColor="FFF2CC")  # cells for you to fill by hand

README = [
    "Dec corn history for corn-wasde-edge. Needs a Bloomberg terminal with the Excel add-in.",
    "",
    "1. Index sheet first: each row should show a security name (e.g. 'CORN FUTURE Dec05').",
    "   '#N/A Invalid Security' means the ticker format is wrong. Check it with C A Comdty CT <GO>,",
    "   then fix the ticker on the Index sheet and in that contract's sheet (cell A2).",
    "2. Bloomberg tab -> Refresh Workbook (or Refresh All). The 26 'CZyy' sheets fill with daily",
    "   rows: date, PX_SETTLE, PX_LAST, PX_VOLUME, OPEN_INT. Wait until no cell says #N/A Requesting.",
    "   If a sheet shows only ONE row, click A2, press F2 then Enter so the add-in redraws it.",
    "3. Consensus sheet (optional, high value): for each report, the analyst survey average US corn",
    "   yield before the report (Bloomberg or Reuters survey). Fill the yellow cells and give the",
    "   source/ticker. survey_date = the day the survey was PUBLISHED (must be before the report).",
    "   Leave blank what you cannot find; partial coverage is fine. Search the terminal news for e.g.",
    "   'USDA crop production survey corn yield', or ask the help desk (F1 F1) for the survey tickers.",
    "   Use ONE source for all years if possible (Bloomberg survey, else Reuters), not a mix.",
    "3b. IVyy sheets (options, for analysis S5): implied vols on options on that Dec contract.",
    "   Before refreshing, check the field names with  C Z05 Comdty FLDS <GO>  and search 'implied vol'.",
    "   Keep the column ORDER: ATM call IV, ATM put IV, 25-delta call IV, 25-delta put IV. If a field",
    "   does not exist, use the closest one (e.g. a 25-delta or 90/110% moneyness vol) and write its",
    "   name in row 1; a blank column is fine. History before ~2008 may be patchy: that is fine.",
    "4. Make a values-only copy: on every sheet select all, Copy, Paste Special -> Values.",
    "   Save as data/bloomberg/bbg_dec_corn_export.xlsx (keep the sheet names).",
    "5. Back home: python -m src.ingest_bloomberg",
    "",
    "Licence: Bloomberg data is for your own research only. data/bloomberg/ is gitignored: never",
    "commit or share the export.",
]


def ticker(year: int) -> str:
    return f"C Z{year % 100:02d} Comdty"


def sheet_name(year: int) -> str:
    return f"CZ{year % 100:02d}"


def iv_sheet_name(year: int) -> str:
    return f"IV{year % 100:02d}"


def bdh_formula(year: int, fields: list[str] = FIELDS) -> str:
    """Daily history for the whole contract year (the contract expires mid-December).

    Options: Dir=V vertical, Dts=S show dates, Sort=A oldest first, Days=T trading days only.
    """
    return (f'=BDH("{ticker(year)}","{",".join(fields)}","{year}0101","{year}1231",'
            f'"Dir=V","Dts=S","Sort=A","Days=T")')


def build_template(path: Path = TEMPLATE) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "README"
    for i, line in enumerate(README, start=1):
        ws.cell(i, 1, line)
    ws.column_dimensions["A"].width = 100

    idx = wb.create_sheet("Index")
    for j, h in enumerate(["contract_year", "ticker", "sheet", "security_name", "last_tradeable_dt"], 1):
        idx.cell(1, j, h).font = BOLD
    for i, y in enumerate(YEARS, start=2):
        idx.cell(i, 1, y)
        idx.cell(i, 2, ticker(y))
        idx.cell(i, 3, sheet_name(y))
        idx.cell(i, 4, f'=BDP(B{i},"SECURITY_NAME")')
        idx.cell(i, 5, f'=BDP(B{i},"LAST_TRADEABLE_DT")')
    for col, w in zip("ABCDE", [14, 16, 8, 30, 18]):
        idx.column_dimensions[col].width = w

    for y in YEARS:
        s = wb.create_sheet(sheet_name(y))
        for j, h in enumerate(["date"] + FIELDS, 1):
            s.cell(1, j, h).font = BOLD
            s.column_dimensions[get_column_letter(j)].width = 13
        s.cell(2, 1, bdh_formula(y))  # BDH fills A2:E<n> itself

    for y in YEARS:
        s = wb.create_sheet(iv_sheet_name(y))
        for j, h in enumerate(["date"] + OPT_FIELDS, 1):
            s.cell(1, j, h).font = BOLD
            s.column_dimensions[get_column_letter(j)].width = 30 if j > 1 else 13
        s.cell(2, 1, bdh_formula(y, OPT_FIELDS))

    con = wb.create_sheet("Consensus")
    heads = CONSENSUS_COLUMNS
    for j, h in enumerate(heads, 1):
        con.cell(1, j, h).font = BOLD
        con.column_dimensions[get_column_letter(j)].width = 16
    r = 2
    for y in YEARS:
        for m in REPORT_MONTHS:
            con.cell(r, 1, y)
            con.cell(r, 2, m)
            for j in range(3, len(heads) + 1):
                con.cell(r, j).fill = INPUT
            r += 1

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


if __name__ == "__main__":
    p = build_template()
    print(f"wrote {p}")
    print("example formula:", bdh_formula(2005))
