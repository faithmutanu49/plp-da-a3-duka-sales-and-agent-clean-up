"""Reusable cleaning pipeline for the mobile-money agent network extract.

Usage
-----
    import pandas as pd
    from cleaning_pipeline import clean_agent_data

    txns = pd.read_csv("agent_transactions.csv")
    agents = pd.read_csv("agents.csv")
    clean_df, log = clean_agent_data(txns, agents)

Every rule is applied in code (no hard-coded row numbers, no manual edits), so the
same function can be re-run on a fresh extract from the legacy system.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

CANONICAL_TYPES = {"deposit": "Deposit", "withdrawal": "Withdrawal"}
UNKNOWN_COUNTY = "Unknown"
IQR_MULTIPLIER = 1.5

LOG_COLUMNS = ["step", "dimension", "issue", "action",
               "rows_affected", "rows_before", "rows_after"]


def clean_agent_data(txns: pd.DataFrame, agents: pd.DataFrame):
    """Audit-driven cleaning of the agent transaction extract.

    Parameters
    ----------
    txns : DataFrame
        Raw transactions with columns ``txn_id, agent_id, txn_type, amount, txn_date``.
        ``amount`` may be numeric or text; ``txn_date`` may mix ``YYYY-MM-DD`` and
        ``YYYY/MM/DD``.
    agents : DataFrame
        Agent register with columns ``agent_id, county, onboarded``.

    Returns
    -------
    clean_df : DataFrame
        One row per unique ``txn_id`` with columns ``txn_id, agent_id, county,
        agent_known, txn_type, amount, amount_imputed, is_outlier, txn_date``.
        ``txn_type`` is only "Deposit"/"Withdrawal", ``amount`` is numeric (float),
        ``txn_date`` is datetime64 (write it with ``strftime('%Y-%m-%d')`` for ISO CSV).
    log : DataFrame
        One row per cleaning rule with the dimension it addresses, the action taken
        and the number of rows affected / rows before / rows after. Intended for
        review by the data governance team.

    Rules applied, in order
    -----------------------
    1. Standardise identifiers (trim whitespace, upper-case) - Consistency.
    2. Standardise ``txn_type`` to exactly "Deposit" / "Withdrawal" - Consistency.
    3. Parse ``txn_date`` (both separators) to datetime - Validity.
    4. Parse ``amount`` to numeric; text such as "N/A", blanks and non-positive
       values become missing - Validity.
    5. Remove duplicate ``txn_id`` rows, preferring the copy whose agent is in the
       register and whose amount is present - Uniqueness.
    6. Impute missing amounts with the median of observed amounts for the same
       ``txn_type`` and set ``amount_imputed`` - Completeness.
    7. Flag IQR outliers (computed on observed amounts only) in ``is_outlier``;
       values are kept, not altered - Accuracy.
    8. Left-join the agent register for ``county``; unknown agents are kept with
       county "Unknown" and ``agent_known`` False - Validity (referential integrity).
    9. Report (without altering rows) future-dated transactions and transactions
       dated before the agent's onboarding date - Timeliness.
    """
    log_rows: list[dict] = []

    def add(step, dimension, issue, action, affected, before, after):
        log_rows.append({"step": step, "dimension": dimension, "issue": issue,
                         "action": action, "rows_affected": int(affected),
                         "rows_before": int(before), "rows_after": int(after)})

    df = txns.copy()
    reg = agents.copy()
    n_in = len(df)
    add(0, "-", "Raw extract loaded", "none", 0, n_in, n_in)

    # 1. Identifiers -------------------------------------------------------
    for col in ("txn_id", "agent_id"):
        raw = df[col].astype("string")
        tidy = raw.str.strip().str.upper()
        changed = (raw != tidy).fillna(False).sum()
        df[col] = tidy
        add(1, "Consistency", f"{col} has stray whitespace / mixed case",
            "strip + upper-case", changed, len(df), len(df))
    reg["agent_id"] = reg["agent_id"].astype("string").str.strip().str.upper()

    # 2. txn_type ----------------------------------------------------------
    raw_type = df["txn_type"].astype("string")
    key = raw_type.str.strip().str.lower()
    mapped = key.map(CANONICAL_TYPES)
    changed = (raw_type != mapped).fillna(True).sum()
    unmapped = (mapped.isna()).sum()
    df["txn_type"] = mapped
    add(2, "Consistency", "txn_type has case/whitespace variants "
        f"({raw_type.nunique(dropna=False)} distinct raw values)",
        "trim, lower-case, map to Deposit/Withdrawal", changed, len(df), len(df))
    add(2, "Validity", "txn_type not recognisable as Deposit/Withdrawal",
        "left missing (not guessed)", unmapped, len(df), len(df))

    # 3. txn_date ----------------------------------------------------------
    raw_date = df["txn_date"].astype("string").str.strip()
    slashed = raw_date.str.contains("/", regex=False).fillna(False).sum()
    parsed = pd.to_datetime(raw_date.str.replace("/", "-", regex=False),
                            format="%Y-%m-%d", errors="coerce")
    bad_dates = (parsed.isna() & raw_date.notna()).sum()
    df["txn_date"] = parsed
    add(3, "Validity", "txn_date uses YYYY/MM/DD instead of ISO YYYY-MM-DD",
        "replace '/' with '-' and parse to datetime", slashed, len(df), len(df))
    add(3, "Validity", "txn_date cannot be parsed at all",
        "set to NaT (kept, reported)", bad_dates, len(df), len(df))

    # 4. amount ------------------------------------------------------------
    raw_amt = df["amount"].astype("string").str.strip().str.replace(",", "", regex=False)
    num = pd.to_numeric(raw_amt, errors="coerce").astype(float)
    blank = (df["amount"].isna() | raw_amt.eq("")).fillna(True)
    invalid_text = (num.isna() & ~blank).sum()
    non_positive = (num <= 0).sum()
    num = num.where(num > 0)
    df["amount"] = num
    add(4, "Completeness", "amount is blank / NaN (includes the text 'N/A' when "
        "read with pandas defaults)", "converted to missing", blank.sum(),
        len(df), len(df))
    add(4, "Validity", "amount is non-numeric text that survives default NA parsing",
        "coerced to missing", invalid_text, len(df), len(df))
    add(4, "Validity", "amount is zero or negative", "set to missing",
        non_positive, len(df), len(df))

    # 5. Duplicates --------------------------------------------------------
    before = len(df)
    exact_dups = df.duplicated(keep="first").sum()
    id_dups = df.duplicated(subset="txn_id", keep="first").sum()
    known = df["agent_id"].isin(reg["agent_id"])
    df["_pref"] = (~known).astype(int) * 2 + df["amount"].isna().astype(int)
    df = (df.sort_values(["txn_id", "_pref"], kind="stable")
            .drop_duplicates(subset="txn_id", keep="first")
            .drop(columns="_pref")
            .reset_index(drop=True))
    add(5, "Uniqueness", f"duplicate txn_id rows ({exact_dups} exact full-row "
        f"duplicates; {id_dups - exact_dups} more share a txn_id but differ in agent_id)",
        "keep one row per txn_id (prefer registered agent, then non-missing amount)",
        before - len(df), before, len(df))

    # 6. Missing amounts ---------------------------------------------------
    miss = df["amount"].isna()
    medians = df.groupby("txn_type")["amount"].median()
    fill = df["txn_type"].map(medians).fillna(df["amount"].median())
    df["amount_imputed"] = miss
    df["amount"] = df["amount"].fillna(fill)
    add(6, "Completeness", "amount missing or invalid after parsing and de-duplication",
        "median of observed amounts for same txn_type; amount_imputed=True",
        miss.sum(), len(df), len(df))

    # 7. Outliers ----------------------------------------------------------
    observed = df.loc[~df["amount_imputed"], "amount"]
    q1, q3 = observed.quantile([0.25, 0.75])
    iqr = q3 - q1
    lower, upper = q1 - IQR_MULTIPLIER * iqr, q3 + IQR_MULTIPLIER * iqr
    df["is_outlier"] = (~df["amount_imputed"]) & ((df["amount"] < lower) | (df["amount"] > upper))
    add(7, "Accuracy", f"amount outside IQR fences [{lower:,.0f}, {upper:,.0f}] "
        f"(Q1={q1:,.0f}, Q3={q3:,.0f})", "flagged in is_outlier; values retained",
        df["is_outlier"].sum(), len(df), len(df))

    # 8. Merge -------------------------------------------------------------
    dup_reg = reg.duplicated(subset="agent_id").sum()
    reg = reg.drop_duplicates(subset="agent_id")
    before = len(df)
    df = df.merge(reg[["agent_id", "county", "onboarded"]], on="agent_id",
                  how="left", validate="m:1")
    df["agent_known"] = df["county"].notna()
    unknown = (~df["agent_known"]).sum()
    df["county"] = df["county"].fillna(UNKNOWN_COUNTY)
    add(8, "Uniqueness", "duplicate agent_id in register", "kept first", dup_reg,
        len(reg) + dup_reg, len(reg))
    add(8, "Validity", "transactions referencing agents absent from the register "
        "(referential integrity)",
        "left join; kept with county='Unknown', agent_known=False", unknown,
        before, len(df))

    onboarded = pd.to_datetime(df.pop("onboarded"), errors="coerce")
    future = (df["txn_date"] > pd.Timestamp.now()).sum()
    pre_onboard = (df["txn_date"] < onboarded).sum()
    add(9, "Timeliness", "transactions dated in the future", "reported only",
        future, len(df), len(df))
    add(9, "Timeliness", "transactions dated before the agent was onboarded",
        "reported only", pre_onboard, len(df), len(df))

    cols = ["txn_id", "agent_id", "county", "agent_known", "txn_type", "amount",
            "amount_imputed", "is_outlier", "txn_date"]
    clean_df = df[cols].sort_values("txn_id").reset_index(drop=True)
    log = pd.DataFrame(log_rows, columns=LOG_COLUMNS)
    return clean_df, log
