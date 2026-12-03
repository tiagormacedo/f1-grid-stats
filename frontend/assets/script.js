// HTML elements
const seasonInput = document.getElementById("season");
const statusElement = document.getElementById("status");
const tableHead = document.getElementById("tableHead");
const tableBody = document.getElementById("tableBody");
const sortableHeaders = tableHead.querySelectorAll("th[data-key]");

// Constants
const COLUMN_COUNT = tableHead.querySelectorAll("th").length;
const MIN_SEASON = 1950;
const MAX_SEASON = new Date().getFullYear();
seasonInput.min = MIN_SEASON;
seasonInput.max = MAX_SEASON;
const SORT_CONFIG = {
    Pos: {
      csvKey: "Pos",
      defaultDir: "ascending"
    },
    Points: {
      csvKey: "Points",
      defaultDir: "descending"
    },
    Avg: {
      csvKey: year => (year >= 2021 ? "AvgWknd" : "Avg"),
      defaultDir: "ascending"
    },
    PAvg: {
      csvKey: year => (year >= 2021 ? "PAvgWknd" : "PAvg"),
      defaultDir: "ascending"
    },
};

// Auxiliary variables
const seasonCache = new Map(); // dictionary to store the parsed CSV file
let currentRows = []; // rows of the season currently displayed
let currentYear = null; // season currently displayed
let statusMessage = "Select a season to load data."; // initial message
let loadToken = 0; // to guard against out-of-order async loads
let sortState = { key: "Pos", dir: "ascending" }; // column and direction to order the table

// Update the aria-sort attribute of the sortable headers. The active column
// gets sortState.dir (ascending or descending) and all other sortable columns
// get none.
function updateAriaSort() {
    for (const th of sortableHeaders) {
        const value = th.dataset.key === sortState.key ? sortState.dir : "none";
        th.setAttribute("aria-sort", value);
    }
}

// Append a status row to the table body. Given a message, append one row
// whose only cell spans all columns and displays the `message`.
function appendStatusRow(message) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = COLUMN_COUNT;
    cell.classList.add("empty");
    cell.textContent = message;
    row.appendChild(cell);
    tableBody.appendChild(row);
}

// Given a SORT_CONFIG csvKey (a fixed string --e.g. Points, ascending,
// descending-- or a function --e.g. year => ...) and the season year,
// return a CSV column name.
function resolveCsvKey(key, year) {
    return typeof key === "function" ? key(year) : key;
}

// Convert a raw CSV cell value into a number. Given a cell value, return
// its numeric value (thousand separators removed). Return null for
// missing, empty, whitespace-only, or non-numeric values.
function toNumber(value) {
    const cleaned = String(value).replace(/,/g, "").trim();
    if (cleaned === "") return null;
    const n = Number(cleaned);
    return Number.isNaN(n) ? null : n;
}

// Sort the rows of a table. Given a certain sortState and a certain
// currentRows, return a copy of currentRows ordered by the active column's
// numeric values (given by sortState) in ascending/descending order (also
// given by sortState). Rows without a usable value always sort last; ties
// keep their original CSV order.
function sortedRows() {
    const csvKey = resolveCsvKey(SORT_CONFIG[sortState.key].csvKey, currentYear);
    const factor = sortState.dir === "ascending" ? 1 : -1;
    return currentRows
        .map(row => ({ row, value: toNumber(row[csvKey]) }))
        .sort((a, b) => {
            if (a.value === null || b.value === null) {
                if (a.value === null && b.value === null) return 0;
                return a.value === null ? 1 : -1;
            }
            return factor * (a.value - b.value);
        })
        .map(entry => entry.row);
}

// Re-render the table body. Clear the table body. If there are no rows,
// append a single status row showing the `statusMessage`. Otherwise, append
// one row per driver (position, driver, points, avg, pavg, races) in sorted
// order. Finally, update the aria-sort attributes of the sortable headers.
function renderTable() {
    tableBody.replaceChildren();
    updateAriaSort();

    if (currentRows.length === 0) {
        if (statusMessage) appendStatusRow(statusMessage);
        return;
    }

    const avgKey = resolveCsvKey(SORT_CONFIG.Avg.csvKey, currentYear);
    const pavgKey = resolveCsvKey(SORT_CONFIG.PAvg.csvKey, currentYear);
    const fragment = document.createDocumentFragment();

    for (const driver of sortedRows()) {
        const row = document.createElement("tr");
        for (const value of [
            driver.Pos,
            driver["Driver"],
            driver["Points"],
            driver[avgKey] ?? driver["Avg"],
            driver[pavgKey] ?? driver["PAvg"],
            driver["Races #"],
        ]) {
            const td = document.createElement("td");
            td.textContent = value ?? "";
            row.appendChild(td);
        }
        fragment.appendChild(row);
    }

    tableBody.appendChild(fragment);
}

// Custom error thrown when the file './data/f1gridstats_<year>_table.csv'
// does not exist or is not found (an HTTP 404 request error).
class SeasonNotFoundError extends Error {
    constructor(year) {
        super(`No CSV for season ${year}`);
        this.name = "SeasonNotFoundError";
    }
}

// Update statusMessage
function setStatus(message) {
  statusMessage = message;
  statusElement.textContent = message ?? "";
}

// Load and display one season table. Given a year, fetch and parse the file
// './data/f1gridstats_<year>_table.csv'; then, render the table. On failure
// the table shows only a row with an error message.
async function loadSeason(year) {
    const token = ++loadToken;

    try {
        if (typeof Papa === "undefined") {
            throw new Error("Papa Parse failed to load from the CDN.");
        }

        let rows = seasonCache.get(year);

        if (!rows) {
            const response = await fetch(`./data/f1gridstats_${year}_table.csv`);
            if (!response.ok) {
                throw response.status === 404
                    ? new SeasonNotFoundError(year)
                    : new Error(`HTTP error: ${response.status}`);
            }
            const csv = await response.text();
            const result = Papa.parse(csv, {
                header: true,
                skipEmptyLines: true,
                transformHeader: name => name.replace(/^\uFEFF/, "").trim(),
            });
            if (result.errors.length > 0) {
                console.warn("CSV parsing warnings:", result.errors);
            }
            rows = result.data.map((row, i) => ({ ...row, Pos: toNumber(row.Pos) ?? i + 1 }));
            seasonCache.set(year, rows);
        }

        if (token !== loadToken) return;

        currentYear = year;
        currentRows = rows;
        if (rows.length === 0) {
            setStatus("No data available for this season.")
        } else {
          setStatus(`Season ${year} loaded — ${rows.length} drivers.`);
        }
        renderTable();
    } catch (error) {
        console.error(error);
        if (token !== loadToken) return;
        currentYear   = null;
        currentRows   = [];
        if (error instanceof SeasonNotFoundError) {
            setStatus(`No data available for the ${year} season.`)
        } else {
            setStatus("Error loading the data.");
        }
        renderTable();
    }
}

// Validate the season entered by the user. Given a raw input value, if it
// is a 4-digit integer between MIN_SEASON (1950) and MAX_SEASON (current
// year), return the value as a number; otherwise return null.
function validateSeason(value) {
    const raw = String(value).trim();
    if (!/^\d{4}$/.test(raw)) return null;
    const year = Number(raw);
    return year >= MIN_SEASON && year <= MAX_SEASON ? year : null;
}

// Add an event listener to the season input field. If the entered value is a
// valid season year, load the season's data. Otherwise, clear some variables
// and re-render the table displaying an error message.
seasonInput.addEventListener("change", () => {
    const year = validateSeason(seasonInput.value);
  if (year === null) {
      loadToken++;
      const raw = seasonInput.value.trim();
      currentYear = null;
      currentRows = [];
      if (raw === "" && !seasonInput.validity.badInput) {
          setStatus("Select a season to load data.");
      } else {
          setStatus(`Please enter a year between ${MIN_SEASON} and ${MAX_SEASON}.`);
      }
      seasonInput.setAttribute("aria-invalid", "true");
      renderTable();
      return;
    } else {
        seasonInput.removeAttribute("aria-invalid");
        loadSeason(year);
    }
});

// Add event listeners to the columns that admit sorting. On click,
// update the sortState (that is, the column key), the sorting direction,
// and re-render the table.
for (const th of sortableHeaders) {
    th.querySelector("button.sort-btn").addEventListener("click", () => {
        const key = th.dataset.key;
        if (sortState.key === key) {
            sortState.dir = sortState.dir === "ascending" ? "descending" : "ascending";
        } else {
            sortState = { key, dir: SORT_CONFIG[key].defaultDir };
        }
        renderTable();
    });
}
