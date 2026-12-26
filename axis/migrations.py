"""The tables of the Axis database, as numbered steps.

`axis.db` runs the steps a database has not had yet, in order, and stores the count in
SQLite's `user_version`. A step that has been merged never changes, because databases have
already run it. To change a table, add a step at the end that keeps the existing rows, and add
its hash to `tests/test_migrations.py`.
"""

# Step 1 keeps IF NOT EXISTS because databases made before steps existed have these tables.
_FIRST_TABLES = (
    """CREATE TABLE IF NOT EXISTS activity_file (
        id INTEGER PRIMARY KEY,
        sha256 TEXT NOT NULL UNIQUE,
        path TEXT NOT NULL,
        account TEXT NOT NULL CHECK (length(account) = 4)
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS activity (
        id INTEGER PRIMARY KEY,
        account TEXT NOT NULL CHECK (length(account) = 4),
        activity_date TEXT NOT NULL,
        process_date TEXT NOT NULL,
        settle_date TEXT NOT NULL,
        instrument TEXT NOT NULL,
        description TEXT NOT NULL,
        trans_code TEXT NOT NULL,
        quantity TEXT,
        quantity_suffix TEXT NOT NULL,
        price TEXT,
        amount TEXT,
        row_key TEXT NOT NULL,
        occurrence INTEGER NOT NULL,
        UNIQUE (account, row_key, occurrence)
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS activity_source (
        file_id INTEGER NOT NULL REFERENCES activity_file (id),
        row_number INTEGER NOT NULL,
        activity_id INTEGER NOT NULL REFERENCES activity (id),
        PRIMARY KEY (file_id, row_number),
        UNIQUE (file_id, activity_id)
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS activity_event (
        activity_id INTEGER PRIMARY KEY REFERENCES activity (id),
        kind TEXT NOT NULL,
        income TEXT NOT NULL CHECK (income IN ('taxable', 'not_taxable', 'none')),
        quantity_change TEXT,
        partner_id INTEGER UNIQUE REFERENCES activity (id),
        open_reason TEXT NOT NULL
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS employer_file (
        id INTEGER PRIMARY KEY,
        sha256 TEXT NOT NULL,
        path TEXT NOT NULL UNIQUE
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS employer_release (id INTEGER PRIMARY KEY,
        file_id INTEGER NOT NULL REFERENCES employer_file (id),
        row_number INTEGER NOT NULL,
        ticker TEXT NOT NULL,
        label TEXT NOT NULL CHECK (label IN ('actual', 'estimate')),
        status TEXT NOT NULL,
        source TEXT NOT NULL,
        vest_date TEXT NOT NULL,
        settlement_date TEXT,
        shares_released TEXT NOT NULL,
        shares_for_tax TEXT NOT NULL,
        shares_kept TEXT NOT NULL,
        basis_per_share TEXT NOT NULL,
        tax_sale_price TEXT,
        tax_sale_proceeds TEXT NOT NULL,
        tax_sale_basis TEXT NOT NULL,
        tax_sale_gain TEXT NOT NULL
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS employer_lot (id INTEGER PRIMARY KEY,
        file_id INTEGER NOT NULL REFERENCES employer_file (id),
        row_number INTEGER NOT NULL,
        ticker TEXT NOT NULL,
        label TEXT NOT NULL CHECK (label IN ('actual', 'estimate')),
        status TEXT NOT NULL,
        source TEXT NOT NULL,
        as_of TEXT NOT NULL,
        vest_date TEXT NOT NULL,
        lot TEXT NOT NULL,
        term TEXT NOT NULL,
        shares TEXT NOT NULL,
        basis_per_share TEXT,
        basis TEXT,
        plan_wash_adjustment TEXT,
        plan_adjusted_basis TEXT NOT NULL,
        plan_adjusted_date TEXT
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS employer_sale (id INTEGER PRIMARY KEY,
        file_id INTEGER NOT NULL REFERENCES employer_file (id),
        row_number INTEGER NOT NULL,
        ticker TEXT NOT NULL,
        label TEXT NOT NULL CHECK (label IN ('actual', 'estimate')),
        status TEXT NOT NULL,
        source TEXT NOT NULL,
        trade_date TEXT NOT NULL,
        settlement_date TEXT,
        shares TEXT NOT NULL,
        price TEXT,
        proceeds TEXT NOT NULL,
        plan_basis TEXT NOT NULL,
        plan_gain TEXT NOT NULL,
        term TEXT NOT NULL,
        term_inferred INTEGER NOT NULL
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS employer_next_vest (id INTEGER PRIMARY KEY,
        file_id INTEGER NOT NULL REFERENCES employer_file (id),
        row_number INTEGER NOT NULL,
        ticker TEXT NOT NULL,
        label TEXT NOT NULL CHECK (label IN ('actual', 'estimate')),
        status TEXT NOT NULL,
        source TEXT NOT NULL,
        vest_date TEXT NOT NULL
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS employer_vest (
        id INTEGER PRIMARY KEY,
        ticker TEXT NOT NULL,
        vest_date TEXT NOT NULL,
        basis_per_share TEXT,
        shares_released TEXT,
        shares_for_tax TEXT,
        shares_kept TEXT,
        shares_held TEXT,
        label TEXT NOT NULL CHECK (label IN ('actual', 'estimate')),
        UNIQUE (ticker, vest_date)
    ) STRICT""",
)

MIGRATIONS: tuple[tuple[str, ...], ...] = (_FIRST_TABLES,)
