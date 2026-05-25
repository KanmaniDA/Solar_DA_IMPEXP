from pathlib import Path
import json
import os
from urllib.parse import quote_plus

import pandas as pd
from sqlalchemy import create_engine

BASE_DIR = Path(r"C:\Users\Kanmani M")
MASTER_FILE = BASE_DIR / "2023 T.Nagar Smart Metering Project RTS  master file and summary 22.05.2025.csv"
OUTPUT_FILE = BASE_DIR / "solar_dash.html"
IMPORT_CSV_FILE = BASE_DIR / "Import Kwh_2023.csv"
EXPORT_CSV_FILE = BASE_DIR / "Export Kwh_2023.csv"

DB_HOST = "localhost"
DB_PORT = "5432"
DB_NAME = "postgres"
DB_USER = "postgres"
DB_PASSWORD = os.getenv("PGPASSWORD", "NewPassword123")

IMPORT_TABLE = "solar_imp23"
EXPORT_TABLE = "solar_exp23"

IMPORT_SLOT_MAP = {
    "06:00-09:00": "6.00 to 09.00 kwh",
    "09:00-16:00": "9.00 to 16.00 kwh",
    "16:00-18:00": "16.00 to 18.00 kwh",
    "18:00-22:00": "18.00 to 22.00 kwh",
    "22:00-06:00": "22.00 to 06.00 kwh",
}

EXPORT_SLOT_MAP = {
    "06:00-09:00": "06.00 to 9.00 kwh",
    "09:00-16:00": "09.00 to 16.00 kwh",
    "16:00-18:00": "16.00 to 18.00 kwh",
    "18:00-22:00": "18.00 to 22.00 kwh",
    "22:00-06:00": "22.00 to 06.00 kwh",
}

NUMERIC_COLUMNS = [
    "import_total_kwh",
    "export_total_kwh",
    "net_kwh",
    *[f"import_{slot_label}" for slot_label in IMPORT_SLOT_MAP],
    *[f"export_{slot_label}" for slot_label in EXPORT_SLOT_MAP],
]

def get_engine():
    connection_url = (
        f"postgresql+psycopg2://{DB_USER}:{quote_plus(DB_PASSWORD)}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
    )
    return create_engine(connection_url)


def load_source_data(connection, table_name: str, fallback_csv: Path) -> pd.DataFrame:
    df = pd.read_sql(f'SELECT * FROM "{table_name}"', connection)
    if not df.empty:
        return df
    if fallback_csv.exists():
        return pd.read_csv(fallback_csv, low_memory=False)
    return df


def resolve_column_name(columns, primary_name: str, aliases: tuple[str, ...] = ()) -> str:
    available = {str(column).strip(): column for column in columns}
    for candidate in (primary_name, *aliases):
        if candidate in available:
            return available[candidate]
    raise KeyError(primary_name)

def load_and_prepare_data() -> pd.DataFrame:
    engine = get_engine()

    with engine.connect() as connection:
        import_df = load_source_data(connection, IMPORT_TABLE, IMPORT_CSV_FILE)
        export_df = load_source_data(connection, EXPORT_TABLE, EXPORT_CSV_FILE)

    master_df = pd.read_csv(MASTER_FILE, low_memory=False)

    import_df.columns = import_df.columns.str.strip()
    export_df.columns = export_df.columns.str.strip()
    master_df.columns = master_df.columns.str.strip()

    import_df = import_df.rename(
        columns={
            "customer_id": "customer_id",
            "RDNG_DATE": "reading_date",
            "Month": "month",
            "Year": "year",
            "peak tot_kwh": "import_total_kwh",
        }
    )
    export_df = export_df.rename(
        columns={
            "customer code": "customer_id",
            "RDNG_DATE": "reading_date",
            "Month": "month",
            "Year": "year",
        }
    )

    import_keep = ["customer_id", "reading_date", "month", "year", "import_total_kwh"]
    export_keep = ["customer_id", "reading_date", "month", "year"]

    for slot_label, source_col in IMPORT_SLOT_MAP.items():
        col_name = f"import_{slot_label}"
        resolved_source_col = resolve_column_name(import_df.columns, source_col)
        import_df[col_name] = pd.to_numeric(import_df[resolved_source_col], errors="coerce")
        import_keep.append(col_name)

    for slot_label, source_col in EXPORT_SLOT_MAP.items():
        col_name = f"export_{slot_label}"
        aliases = ()
        if source_col == "06.00 to 9.00 kwh":
            aliases = ("06.00 to 09.00 kwh",)
        resolved_source_col = resolve_column_name(export_df.columns, source_col, aliases)
        export_df[col_name] = pd.to_numeric(export_df[resolved_source_col], errors="coerce")
        export_keep.append(col_name)

    import_df = import_df[import_keep].copy()
    export_df = export_df[export_keep].copy()

    for frame in (import_df, export_df):
        frame["customer_id"] = frame["customer_id"].astype(str).str.strip()
        frame["reading_date"] = pd.to_numeric(frame["reading_date"], errors="coerce")
        frame["month"] = pd.to_numeric(frame["month"], errors="coerce")
        frame["year"] = pd.to_numeric(frame["year"], errors="coerce")

    import_df["date"] = pd.to_datetime(
        dict(year=import_df["year"], month=import_df["month"], day=import_df["reading_date"]),
        errors="coerce",
    )
    export_df["date"] = pd.to_datetime(
        dict(year=export_df["year"], month=export_df["month"], day=export_df["reading_date"]),
        errors="coerce",
    )

    merged = pd.merge(
        import_df,
        export_df,
        on=["customer_id", "reading_date", "month", "year", "date"],
        how="inner",
    )

    export_slot_cols = [col for col in merged.columns if col.startswith("export_")]
    merged["import_total_kwh"] = pd.to_numeric(merged["import_total_kwh"], errors="coerce")
    merged["export_total_kwh"] = merged[export_slot_cols].sum(axis=1, skipna=True)
    merged["net_kwh"] = merged["import_total_kwh"] - merged["export_total_kwh"]
    merged["month_name"] = merged["date"].dt.strftime("%b")
    merged["date_str"] = merged["date"].dt.strftime("%Y-%m-%d")

    for column in NUMERIC_COLUMNS:
        merged[column] = pd.to_numeric(merged[column], errors="coerce").fillna(0).round(2)

    merged["reading_date"] = merged["reading_date"].fillna(0).astype(int)
    merged["month"] = merged["month"].fillna(0).astype(int)
    merged["year"] = merged["year"].fillna(0).astype(int)

    master_df["Service No"] = master_df["Service No"].astype(str).str.strip()
    master_df["Longitude"] = pd.to_numeric(master_df["Longitude"], errors="coerce")
    master_df["Latitude"] = pd.to_numeric(master_df["Latitude"], errors="coerce")

    master_keep = [
        "Service No",
        "Consumer Name",
        "Region",
        "Circle",
        "Division",
        "Subdivision",
        "Section",
        "Longitude",
        "Latitude",
    ]
    master_df = master_df[master_keep].copy()

    merged = pd.merge(
        merged,
        master_df,
        left_on="customer_id",
        right_on="Service No",
        how="left",
    )

    return merged.sort_values(["date", "customer_id"]).reset_index(drop=True)


def build_dashboard_html(frame: pd.DataFrame) -> str:
    records = frame[
        [
            "customer_id",
            "date_str",
            "reading_date",
            "month",
            "year",
            "month_name",
            "import_total_kwh",
            "export_total_kwh",
            "net_kwh",
            "Consumer Name",
            "Region",
            "Circle",
            "Division",
            "Subdivision",
            "Section",
            "Longitude",
            "Latitude",
            *[f"import_{slot_label}" for slot_label in IMPORT_SLOT_MAP],
            *[f"export_{slot_label}" for slot_label in EXPORT_SLOT_MAP],
        ]
    ].to_dict(orient="records")

    html = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Solar Consumer Analysis Dashboard</title>
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
  <style>
    :root {
      --blue: #1f77b4;
      --orange: #ff7f0e;
      --green: #198754;
      --ink: #17324d;
      --muted: #617487;
      --border: #d9e3ec;
      --surface: #ffffff;
      --page: #eef3f8;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: "Segoe UI", Tahoma, sans-serif;
      background: var(--page);
      color: var(--ink);
    }
    .page {
      max-width: 1680px;
      margin: 0 auto;
      padding: 24px;
    }
    .hero {
      background: linear-gradient(135deg, #0f4c81, #17806d);
      color: #fff;
      padding: 28px;
      border-radius: 8px;
      margin-bottom: 18px;
      box-shadow: 0 10px 24px rgba(14, 43, 73, 0.16);
      text-align: center;
    }
    .hero h1 { margin: 0 0 6px; font-size: 38px; line-height: 1.2; }
    .hero h2 { margin: 0 0 8px; font-size: 20px; font-weight: 600; line-height: 1.25; opacity: 0.96; }
    .hero p { margin: 0; font-size: 15px; opacity: 0.95; }
    .hero a {
      color: #ffffff;
      font-weight: 600;
      text-decoration: underline;
    }

    .section, .card, .insight, .panel {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      box-shadow: 0 8px 22px rgba(16, 24, 40, 0.05);
    }

    .section {
      padding: 18px;
      margin-bottom: 18px;
    }

    .section-title {
      margin: 0 0 14px;
      font-size: 18px;
    }

    .filters {
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      gap: 14px;
      align-items: end;
    }

    .filter-group label {
      display: block;
      margin-bottom: 6px;
      font-size: 13px;
      color: var(--muted);
    }

    .filter-group select,
    .filter-group input,
    .filter-group button {
      width: 100%;
      min-height: 42px;
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 10px 12px;
      background: #fff;
      color: var(--ink);
      font-size: 14px;
    }

    .filter-group button {
      background: #17324d;
      color: #fff;
      cursor: pointer;
      font-weight: 600;
    }

    .cards {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 14px;
      margin-bottom: 18px;
    }

    .card {
      padding: 16px;
      min-height: 110px;
    }

    .card .label {
      font-size: 12px;
      text-transform: uppercase;
      color: var(--muted);
      margin-bottom: 10px;
    }

    .card .value {
      font-size: 28px;
      font-weight: 700;
      line-height: 1.15;
      color: #0f4c81;
    }

    .insights {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 14px;
      margin-bottom: 18px;
    }

    .insight {
      border-left: 4px solid var(--green);
      padding: 16px;
      min-height: 76px;
    }

    .grid-2 {
      display: grid;
      gap: 18px;
      margin-bottom: 18px;
    }

    .grid-2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }

    .panel {
      padding: 12px;
      min-height: 430px;
    }

    .panel-title {
      margin: 4px 4px 12px;
      font-size: 17px;
    }

    .plot {
      width: 100%;
      height: 360px;
    }

    #geoMapChart {
      height: 560px;
    }

    .status {
      margin-top: 10px;
      color: var(--muted);
      font-size: 13px;
    }

    @media (max-width: 1280px) {
      .cards, .insights { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }

    @media (max-width: 900px) {
      .grid-2, .cards, .insights { grid-template-columns: 1fr; }
      .filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }

    @media (max-width: 640px) {
      .filters { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <div class="page">
    <section class="hero">
      <h1>Solar Consumer Analysis Dashboard</h1>
      <h2>T-Nagar Smart Metering Project</h2>
      <p><a href="https://bit.ly/Financial_Monitoring_dashboard" target="_blank" rel="noopener noreferrer">Feeder Analytics</a></p>
    </section>

    <section class="section">
      <h2 class="section-title">Filters</h2>
      <div class="filters">
        <div class="filter-group">
          <label for="yearFilter">Year</label>
          <select id="yearFilter"></select>
        </div>
        <div class="filter-group">
          <label for="monthFilter">Month</label>
          <select id="monthFilter"></select>
        </div>
        <div class="filter-group">
          <label for="dateFilter">Date</label>
          <select id="dateFilter"></select>
        </div>
        <div class="filter-group">
          <label for="customerFilter">Customer ID</label>
          <select id="customerFilter"></select>
        </div>
        <div class="filter-group">
          <label>&nbsp;</label>
          <button id="resetFilters">Reset Filters</button>
        </div>
      </div>
      <div class="status" id="filterStatus"></div>
    </section>

    <section class="cards">
      <div class="card"><div class="label">Total Import kWh</div><div class="value" id="totalImport">0</div></div>
      <div class="card"><div class="label">Total Export kWh</div><div class="value" id="totalExport">0</div></div>
    </section>

    <section class="insights">
      <div class="insight"><strong>Top import customer:</strong> <span id="bestImportCustomer">-</span></div>
      <div class="insight"><strong>Top export customer:</strong> <span id="bestExportCustomer">-</span></div>
      <div class="insight"><strong>Peak import day:</strong> <span id="peakImportDay">-</span></div>
      <div class="insight"><strong>Peak export day:</strong> <span id="peakExportDay">-</span></div>
    </section>

    <section class="grid-2">
      <div class="panel">
        <h3 class="panel-title">Monthly Energy Overview</h3>
        <div id="monthlyChart" class="plot"></div>
      </div>
      <div class="panel">
        <h3 class="panel-title">Daily Trend</h3>
        <div id="dailyChart" class="plot"></div>
      </div>
    </section>

    <section class="grid-2">
      <div class="panel">
        <h3 class="panel-title">Time-Slot Import vs Export</h3>
        <div id="slotChart" class="plot"></div>
      </div>
      <div class="panel">
        <h3 class="panel-title">Geographical Map by Service No</h3>
        <div id="geoMapChart" class="plot"></div>
      </div>
    </section>

    <section class="grid-2">
      <div class="panel">
        <h3 class="panel-title">Top 10 Customers by Import</h3>
        <div id="topImportChart" class="plot"></div>
      </div>
      <div class="panel">
        <h3 class="panel-title">Top 10 Customers by Export</h3>
        <div id="topExportChart" class="plot"></div>
      </div>
    </section>

    <section class="grid-2">
      <div class="panel">
        <h3 class="panel-title">Lowest 10 Customers by Import</h3>
        <div id="lowImportChart" class="plot"></div>
      </div>
      <div class="panel">
        <h3 class="panel-title">Lowest 10 Customers by Export</h3>
        <div id="lowExportChart" class="plot"></div>
      </div>
    </section>
  </div>

  <script>
    const allRows = __DATA__;
    const slotLabels = ["06:00-09:00", "09:00-16:00", "16:00-18:00", "18:00-22:00", "22:00-06:00"];
    const defaultOption = "All";

    const filters = {
      year: document.getElementById("yearFilter"),
      month: document.getElementById("monthFilter"),
      date: document.getElementById("dateFilter"),
      customer: document.getElementById("customerFilter"),
    };

    function round2(value) {
      return Math.round((Number(value || 0) + Number.EPSILON) * 100) / 100;
    }

    function formatNumber(value) {
      return round2(value).toLocaleString("en-IN", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      });
    }

    function formatWhole(value) {
      return Number(value || 0).toLocaleString("en-IN");
    }

    function normalizeText(value) {
      return String(value || "").trim().toLowerCase();
    }

    function uniqueValues(rows, key, sortMode = "string") {
      const values = [...new Set(rows.map((row) => row[key]).filter((value) => value !== null && value !== ""))];
      if (sortMode === "number") return values.sort((a, b) => Number(a) - Number(b));
      return values.sort();
    }

    function populateSelect(select, values, selectedValue) {
      const safeSelected = values.includes(selectedValue) ? selectedValue : defaultOption;
      const options = [defaultOption, ...values];
      select.innerHTML = options.map((value) => `<option value="${value}">${value}</option>`).join("");
      select.value = safeSelected;
    }

    function filterRows(criteria = {}) {
      const current = {
        year: criteria.year ?? filters.year.value ?? defaultOption,
        month: criteria.month ?? filters.month.value ?? defaultOption,
        date: criteria.date ?? filters.date.value ?? defaultOption,
        customer: criteria.customer ?? filters.customer.value ?? defaultOption,
      };

      return allRows.filter((row) => {
        const yearMatch = current.year === defaultOption || String(row.year) === String(current.year);
        const monthMatch = current.month === defaultOption || String(row.month) === String(current.month);
        const dateMatch = current.date === defaultOption || row.date_str === current.date;
        const customerMatch = current.customer === defaultOption || row.customer_id === current.customer;

        return yearMatch && monthMatch && dateMatch && customerMatch;
      });
    }

    function rowsForOptionPopulation() {
      return {
        year: filterRows({}),
        month: filterRows({
          year: filters.year.value
        }),
        date: filterRows({
          year: filters.year.value,
          month: filters.month.value
        }),
        customer: filterRows({
          year: filters.year.value,
          month: filters.month.value,
          date: filters.date.value
        }),
      };
    }

    function syncFilterOptions() {
      const sources = rowsForOptionPopulation();
      populateSelect(filters.year, uniqueValues(sources.year, "year", "number").map(String), filters.year.value);
      populateSelect(filters.month, uniqueValues(sources.month, "month", "number").map(String), filters.month.value);
      populateSelect(filters.date, uniqueValues(sources.date, "date_str"), filters.date.value);
      populateSelect(filters.customer, uniqueValues(sources.customer, "customer_id"), filters.customer.value);
    }

    function aggregateBy(rows, keyBuilder) {
      const map = new Map();
      rows.forEach((row) => {
        const key = keyBuilder(row);
        if (!map.has(key)) {
          map.set(key, { import_total_kwh: 0, export_total_kwh: 0, net_kwh: 0 });
        }
        const item = map.get(key);
        item.import_total_kwh += Number(row.import_total_kwh || 0);
        item.export_total_kwh += Number(row.export_total_kwh || 0);
        item.net_kwh += Number(row.net_kwh || 0);
      });
      return map;
    }

    function customerSummary(rows) {
      const map = aggregateBy(rows, (row) => row.customer_id);
      return [...map.entries()].map(([customer_id, values]) => ({
        customer_id: String(customer_id),
        import_total_kwh: round2(values.import_total_kwh),
        export_total_kwh: round2(values.export_total_kwh),
        net_kwh: round2(values.net_kwh),
      }));
    }

    function monthlySummary(rows) {
      const map = new Map();
      rows.forEach((row) => {
        const key = `${row.year}-${String(row.month).padStart(2, "0")}`;
        if (!map.has(key)) {
          map.set(key, {
            year: row.year,
            month: row.month,
            month_name: row.month_name,
            import_total_kwh: 0,
            export_total_kwh: 0,
            net_kwh: 0,
          });
        }
        const item = map.get(key);
        item.import_total_kwh += Number(row.import_total_kwh || 0);
        item.export_total_kwh += Number(row.export_total_kwh || 0);
        item.net_kwh += Number(row.net_kwh || 0);
      });
      return [...map.values()]
        .sort((a, b) => (a.year - b.year) || (a.month - b.month))
        .map((item) => ({
          ...item,
          import_total_kwh: round2(item.import_total_kwh),
          export_total_kwh: round2(item.export_total_kwh),
          net_kwh: round2(item.net_kwh),
          label: `${item.month_name} ${item.year}`,
        }));
    }

    function dailySummary(rows) {
      const map = new Map();
      rows.forEach((row) => {
        if (!map.has(row.date_str)) {
          map.set(row.date_str, {
            date_str: row.date_str,
            import_total_kwh: 0,
            export_total_kwh: 0,
            net_kwh: 0,
          });
        }
        const item = map.get(row.date_str);
        item.import_total_kwh += Number(row.import_total_kwh || 0);
        item.export_total_kwh += Number(row.export_total_kwh || 0);
        item.net_kwh += Number(row.net_kwh || 0);
      });
      return [...map.values()].sort((a, b) => a.date_str.localeCompare(b.date_str));
    }

    function slotSummary(rows) {
      return slotLabels.map((slot) => {
        const importKey = `import_${slot}`;
        const exportKey = `export_${slot}`;
        const importValue = rows.reduce((sum, row) => sum + Number(row[importKey] || 0), 0);
        const exportValue = rows.reduce((sum, row) => sum + Number(row[exportKey] || 0), 0);
        return {
          slot,
          import_kwh: round2(importValue),
          export_kwh: round2(exportValue),
        };
      });
    }

    function mapSummary(rows) {
      const map = new Map();

      rows.forEach((row) => {
        if (row.Latitude == null || row.Longitude == null) return;
        const lat = Number(row.Latitude);
        const lon = Number(row.Longitude);
        if (Number.isNaN(lat) || Number.isNaN(lon)) return;

        const key = String(row.customer_id);

        if (!map.has(key)) {
          map.set(key, {
            customer_id: String(row.customer_id),
            consumer_name: row["Consumer Name"] || "",
            region: row["Region"] || "",
            circle: row["Circle"] || "",
            division: row["Division"] || "",
            subdivision: row["Subdivision"] || "",
            section: row["Section"] || "",
            latitude: lat,
            longitude: lon,
            import_total_kwh: 0,
            export_total_kwh: 0,
            net_kwh: 0,
          });
        }

        const item = map.get(key);
        item.import_total_kwh += Number(row.import_total_kwh || 0);
        item.export_total_kwh += Number(row.export_total_kwh || 0);
        item.net_kwh += Number(row.net_kwh || 0);
      });

      return [...map.values()];
    }

    function updateCards(rows, dailyRows, customerRows) {
      const totalImport = round2(rows.reduce((sum, row) => sum + Number(row.import_total_kwh || 0), 0));
      const totalExport = round2(rows.reduce((sum, row) => sum + Number(row.export_total_kwh || 0), 0));

      document.getElementById("totalImport").textContent = formatNumber(totalImport);
      document.getElementById("totalExport").textContent = formatNumber(totalExport);

      const bestImport = [...customerRows].sort((a, b) => b.import_total_kwh - a.import_total_kwh)[0];
      const bestExport = [...customerRows].sort((a, b) => b.export_total_kwh - a.export_total_kwh)[0];
      const peakImportDay = [...dailyRows].sort((a, b) => b.import_total_kwh - a.import_total_kwh)[0];
      const peakExportDay = [...dailyRows].sort((a, b) => b.export_total_kwh - a.export_total_kwh)[0];

      document.getElementById("bestImportCustomer").textContent = bestImport
        ? `${bestImport.customer_id} (${formatNumber(bestImport.import_total_kwh)} kWh)`
        : "-";
      document.getElementById("bestExportCustomer").textContent = bestExport
        ? `${bestExport.customer_id} (${formatNumber(bestExport.export_total_kwh)} kWh)`
        : "-";
      document.getElementById("peakImportDay").textContent = peakImportDay
        ? `${peakImportDay.date_str} (${formatNumber(peakImportDay.import_total_kwh)} kWh)`
        : "-";
      document.getElementById("peakExportDay").textContent = peakExportDay
        ? `${peakExportDay.date_str} (${formatNumber(peakExportDay.export_total_kwh)} kWh)`
        : "-";
    }

    function commonPlotLayout() {
      return {
        margin: { l: 50, r: 30, t: 10, b: 50 },
        paper_bgcolor: "#ffffff",
        plot_bgcolor: "#ffffff",
        font: { family: "Segoe UI", color: "#17324d" },
        legend: { orientation: "h", y: 1.12, x: 0 },
      };
    }

    function renderGeoMap(rows, customerRows) {
      const mapRows = mapSummary(rows);
      const rankedCustomers = [...customerRows].sort((a, b) => b.import_total_kwh - a.import_total_kwh);
      const topTenIds = new Set(rankedCustomers.slice(0, 10).map((row) => row.customer_id));
      const bottomTenIds = new Set([...rankedCustomers].reverse().slice(0, 10).map((row) => row.customer_id));

      function hoverText(row) {
        return (
          `<b>${row.consumer_name || row.customer_id}</b><br>` +
          `<b>Service No:</b> ${row.customer_id}<br>` +
          `<b>Region:</b> ${row.region}<br>` +
          `<b>Circle:</b> ${row.circle}<br>` +
          `<b>Division:</b> ${row.division}<br>` +
          `<b>Subdivision:</b> ${row.subdivision}<br>` +
          `<b>Section:</b> ${row.section}<br>` +
          `<b>Import:</b> ${formatNumber(row.import_total_kwh)} kWh<br>` +
          `<b>Export:</b> ${formatNumber(row.export_total_kwh)} kWh<br>` +
          `<b>Net:</b> ${formatNumber(row.net_kwh)} kWh<extra></extra>`
        );
      }

      function buildMapTrace(name, traceRows, color) {
        return {
          type: "scattermapbox",
          name,
          lat: traceRows.map((row) => row.latitude),
          lon: traceRows.map((row) => row.longitude),
          mode: "markers",
          text: traceRows.map((row) => hoverText(row)),
          hovertemplate: "%{text}",
          marker: {
            size: traceRows.map((row) => Math.max(12, Math.min(24, row.import_total_kwh / 10000 + 8))),
            color,
            line: { color: "#ffffff", width: 1.4 },
            opacity: 0.9,
          },
        };
      }

      const topRows = mapRows.filter((row) => topTenIds.has(row.customer_id));
      const bottomRows = mapRows.filter((row) => bottomTenIds.has(row.customer_id) && !topTenIds.has(row.customer_id));
      const otherRows = mapRows.filter((row) => !topTenIds.has(row.customer_id) && !bottomTenIds.has(row.customer_id));

      const traces = [
        buildMapTrace("Top 10 Customers", topRows, "#d62828"),
        buildMapTrace("Lower 10 Customers", bottomRows, "#f4a261"),
        buildMapTrace("Remaining Customers", otherRows, "#3a86ff"),
      ].filter((trace) => trace.lat.length);

      Plotly.react(
        "geoMapChart",
        traces,
        {
          margin: { l: 10, r: 10, t: 10, b: 10 },
          mapbox: {
            style: "carto-positron",
            center: { lat: 13.04, lon: 80.23 },
            zoom: 11,
          },
          legend: { orientation: "h", y: 1.02, x: 0 },
          paper_bgcolor: "#ffffff",
          plot_bgcolor: "#ffffff",
        },
        { responsive: true, displayModeBar: false }
      );
    }

    function renderRankingChart(targetId, customerRows, field, color, ascending) {
      const ranked = [...customerRows]
        .sort((a, b) => ascending ? a[field] - b[field] : b[field] - a[field])
        .slice(0, 10)
        .sort((a, b) => a[field] - b[field])
        .map((row) => ({ ...row, customer_id: String(row.customer_id) }));

      const labels = ranked.map((row) => row.customer_id);

      Plotly.react(
        targetId,
        [{
          type: "bar",
          orientation: "h",
          x: ranked.map((row) => row[field]),
          y: labels,
          text: ranked.map((row) => formatNumber(row[field])),
          textposition: "outside",
          cliponaxis: false,
          marker: { color, line: { color: "#ffffff", width: 1.2 } },
          hovertemplate: "%{y}: %{x:,.2f}<extra></extra>",
        }],
        {
          ...commonPlotLayout(),
          showlegend: false,
          margin: { l: 110, r: 60, t: 10, b: 50 },
          xaxis: { title: "kWh", gridcolor: "#dfe7ef", zerolinecolor: "#dfe7ef" },
          yaxis: {
            title: "Customer ID",
            type: "category",
            categoryorder: "array",
            categoryarray: labels,
            automargin: true,
          },
        },
        { responsive: true, displayModeBar: false }
      );
    }

    function renderCharts(rows) {
      const monthlyRows = monthlySummary(rows);
      const dailyRows = dailySummary(rows);
      const customerRows = customerSummary(rows);
      const slotRows = slotSummary(rows);

      updateCards(rows, dailyRows, customerRows);
      renderGeoMap(rows, customerRows);

      Plotly.react("monthlyChart", [
        { type: "bar", x: monthlyRows.map((r) => r.label), y: monthlyRows.map((r) => r.import_total_kwh), name: "Import", marker: { color: "#1f77b4" } },
        { type: "bar", x: monthlyRows.map((r) => r.label), y: monthlyRows.map((r) => r.export_total_kwh), name: "Export", marker: { color: "#ff7f0e" } },
        { type: "scatter", x: monthlyRows.map((r) => r.label), y: monthlyRows.map((r) => r.net_kwh), name: "Net", mode: "lines+markers", line: { color: "#198754", width: 3 }, yaxis: "y2" }
      ], {
        ...commonPlotLayout(),
        barmode: "group",
        yaxis: { title: "Import / Export kWh" },
        yaxis2: { title: "Net kWh", overlaying: "y", side: "right" },
      }, { responsive: true, displayModeBar: false });

      Plotly.react("dailyChart", [
        { type: "scatter", mode: "lines", x: dailyRows.map((r) => r.date_str), y: dailyRows.map((r) => r.import_total_kwh), name: "Import", line: { color: "#1f77b4", width: 2 } },
        { type: "scatter", mode: "lines", x: dailyRows.map((r) => r.date_str), y: dailyRows.map((r) => r.export_total_kwh), name: "Export", line: { color: "#ff7f0e", width: 2 } },
        { type: "scatter", mode: "lines", x: dailyRows.map((r) => r.date_str), y: dailyRows.map((r) => r.net_kwh), name: "Net", line: { color: "#198754", width: 2 } }
      ], {
        ...commonPlotLayout(),
        xaxis: { title: "Date" },
        yaxis: { title: "kWh" },
      }, { responsive: true, displayModeBar: false });

      Plotly.react("slotChart", [
        { type: "bar", x: slotRows.map((r) => r.slot), y: slotRows.map((r) => r.import_kwh), name: "Import", marker: { color: "#1f77b4" } },
        { type: "bar", x: slotRows.map((r) => r.slot), y: slotRows.map((r) => r.export_kwh), name: "Export", marker: { color: "#ff7f0e" } }
      ], {
        ...commonPlotLayout(),
        barmode: "group",
        xaxis: { title: "Time Slot" },
        yaxis: { title: "kWh" },
      }, { responsive: true, displayModeBar: false });

      renderRankingChart("topImportChart", customerRows, "import_total_kwh", "#1f77b4", false);
      renderRankingChart("topExportChart", customerRows, "export_total_kwh", "#ff7f0e", false);
      renderRankingChart("lowImportChart", customerRows, "import_total_kwh", "#2a9d8f", true);
      renderRankingChart("lowExportChart", customerRows, "export_total_kwh", "#d97706", true);
    }

    function updateStatus(rows) {
      const activeFilters = [];
      if (filters.year.value !== defaultOption) activeFilters.push(`Year: ${filters.year.value}`);
      if (filters.month.value !== defaultOption) activeFilters.push(`Month: ${filters.month.value}`);
      if (filters.date.value !== defaultOption) activeFilters.push(`Date: ${filters.date.value}`);
      if (filters.customer.value !== defaultOption) activeFilters.push(`Customer ID: ${filters.customer.value}`);
      const suffix = activeFilters.length ? ` | ${activeFilters.join(" | ")}` : "";
      document.getElementById("filterStatus").textContent = `Matched ${formatWhole(rows.length)} records${suffix}`;
    }

    function refreshDashboard() {
      syncFilterOptions();
      const rows = filterRows();
      updateStatus(rows);
      renderCharts(rows);
    }

    [filters.year, filters.month, filters.date, filters.customer].forEach((select) => {
      select.addEventListener("change", refreshDashboard);
    });

    document.getElementById("resetFilters").addEventListener("click", () => {
      filters.year.value = defaultOption;
      filters.month.value = defaultOption;
      filters.date.value = defaultOption;
      filters.customer.value = defaultOption;
      refreshDashboard();
    });

    populateSelect(filters.year, uniqueValues(allRows, "year", "number").map(String), defaultOption);
    populateSelect(filters.month, uniqueValues(allRows, "month", "number").map(String), defaultOption);
    populateSelect(filters.date, uniqueValues(allRows, "date_str"), defaultOption);
    populateSelect(filters.customer, uniqueValues(allRows, "customer_id"), defaultOption);
    refreshDashboard();
  </script>
</body>
</html>
"""
    return html.replace("__DATA__", json.dumps(records))


def main() -> None:
    df = load_and_prepare_data()
    if df.empty:
        raise ValueError("No matching import/export records were found.")

    html = build_dashboard_html(df)
    OUTPUT_FILE.write_text(html, encoding="utf-8")
    print(f"Created dashboard: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
