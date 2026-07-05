import logging, re
import pandas as pd

logger = logging.getLogger(__name__)


def normalize_text(value):

    if pd.isna(value):
        return value

    if not isinstance(value, str):
        return value

    value = value.replace("\xa0", " ")
    value = re.sub(r"\s+", " ", value)

    return value.strip()


def visible_whitespace(value):

    if pd.isna(value):
        return value

    return (
        str(value)
        .replace(" ", "·")
        .replace("\t", "→")
        .replace("\n", "↵")
        .replace("\r", "↵")
    )


def detect_column_issues(series, col_name):

    cleaned = series.apply(normalize_text)

    issues = []
    max_samples = 1

    for idx, original, normalized in zip(series.index, series, cleaned):

        if pd.isna(original) and pd.isna(normalized):
            continue

        original_cmp = str(original) if not pd.isna(original) else original

        if original_cmp != normalized:
            issues.append({
            "index": idx,
            "original": visible_whitespace(original),
            "proposed": visible_whitespace(normalized)
        })

        if len(issues) >= max_samples:
            break

    if not issues:
        return None, cleaned
    
    issue_count = sum((str(o) if not pd.isna(o) else o) != n for o, n in zip(series, cleaned))

    return {
        "column": col_name,
        "issue_count": issue_count,
        "samples": issues
    }, cleaned


def detect_casing_inconsistency(series, col_name):

    normalized_map = {}
    affected_cells = 0

    for val in series.dropna():

        cleaned = normalize_text(val)
        key = cleaned.casefold()

        if key not in normalized_map:
            normalized_map[key] = {
                "counts": {},
                "variants": []
            }

        normalized_map[key]["counts"][cleaned] = normalized_map[key]["counts"].get(cleaned, 0) + 1

        if cleaned not in normalized_map[key]["variants"]:
            normalized_map[key]["variants"].append(cleaned)

    inconsistencies = []
    canonical_map = {}

    affected_cells = 0

    for item in normalized_map.values():

        if len(item["variants"]) > 1:

            canonical = max(item["counts"].items(), key=lambda x: x[1])[0]

            affected_cells += sum(
                count
                for variant, count in item["counts"].items()
                if variant != canonical
)

            for variant in item["variants"]:
                canonical_map[variant] = canonical

            inconsistencies.append({
                "normalized": canonical,
                "variants": item["variants"]
            })

    if not inconsistencies:
        return None, {}

    return {
    "column": col_name,
    "inconsistencies": inconsistencies,
    "issue_count": affected_cells
}, canonical_map


def analyze_text_quality(df, apply=False, issue_logger=None, change_logger=None):

    report = {
        "columns_analyzed": [],
        "issues": [],
        "casing_inconsistencies": []
    }


    def _analyze_column(col):
        original_col = df[col].copy()

        issue_report, cleaned_col = detect_column_issues(original_col, col)

        casing_report, canonical_map = detect_casing_inconsistency(original_col, col)

        return original_col, cleaned_col, issue_report, casing_report, canonical_map


    def _log_text_issues(col, issue_report, casing_report, original_col, canonical_map):

        if issue_report and issue_logger:

            for detail in issue_report["samples"]:
                issue_logger.record(
                    entity_type="cell",
                    row=detail["index"],
                    column=col,
                    value=detail["original"],
                    issue_type="spacing",
                    rule="standardisation"
                )

        if casing_report:
            _log_casing_issues(col, original_col, canonical_map)


    def _log_casing_issues(col, original_col, canonical_map):

        if not issue_logger:
            return

        for idx, value in original_col.items():

            if pd.isna(value):
                continue

            cleaned = normalize_text(value)
            canonical = canonical_map.get(cleaned)

            if canonical is None:
                continue

            if cleaned != canonical:
                issue_logger.record(
                    entity_type="cell",
                    row=idx,
                    column=col,
                    value=value,
                    issue_type="casing",
                    rule="casing_consistency"
                )


    def _log_text_changes(col, original_col, cleaned_col):

        if not change_logger:
            return

        changed_mask = original_col.astype(str) != cleaned_col.astype(str)

        for idx in original_col.index[changed_mask]:
            change_logger.record(
            entity_type="cell",
            row=idx,
            column=col,
            old=visible_whitespace(original_col.at[idx]),
            new=visible_whitespace(cleaned_col.at[idx]),
            issue_type="text_quality",
            rule="standardisation"
        )


    def _process_column(col):

        original_col, cleaned_col, issue_report, casing_report, canonical_map = _analyze_column(col)

        if canonical_map:
            cleaned_col = cleaned_col.map(lambda x: canonical_map.get(x, x))

        report["columns_analyzed"].append(col)

        if issue_report:
            report["issues"].append(issue_report)

        if casing_report:
            report["casing_inconsistencies"].append(casing_report)

        has_changes = issue_report is not None or casing_report is not None

        if apply and has_changes:
            _log_text_changes(col, original_col, cleaned_col)
            df[col] = cleaned_col
        elif not apply:
            _log_text_issues(col, issue_report, casing_report, original_col, canonical_map)


    def _build_report():

        affected = {issue["column"] for issue in report["issues"]}

        affected.update(
            casing["column"]
            for casing in report["casing_inconsistencies"]
        )

        report["affected"] = list(affected)

        report["status"] = (
            "auto-resolved"
            if affected and apply
            else "requires review"
        )

        total_issue_cells = (
    sum(issue["issue_count"] for issue in report["issues"])
    + sum(casing["issue_count"] for casing in report["casing_inconsistencies"])
)

        total_cells = df.notna().sum().sum()

        report["percentage_of_dataset"] = (
            round(total_issue_cells / total_cells, 2)
            if (total_cells > 0 and total_issue_cells > 0)
            else 0
        )


    for col in df.columns:

        non_null = df[col].dropna()

        if non_null.empty:
            continue

        if not non_null.map(lambda x: isinstance(x, str)).all():
            continue

        _process_column(col)

    _build_report()

    return df, report


def dedupe_rows(df, apply=False, issue_logger=None, change_logger=None, subset=None):

    def _format_row_sample(row):
        items = list(row.items())
        shown = items[:3]

        parts = [f"{k}:{v}" for k, v in shown]

        remaining = len(items) - len(shown)
        if remaining > 0:
            parts.append(f"(+ {remaining} more columns)")

        return ", ".join(parts)

    def _detect_duplicates():
        duplicated_mask = df.duplicated(subset=subset, keep="first")
        affected = df.index[duplicated_mask].tolist()
        duplicate_ratio = round(len(affected) / len(df), 3) if len(df) else 0.0
        return duplicated_mask, affected, duplicate_ratio

    def _log_duplicate_issues(affected):
        if not issue_logger:
            return

        for idx in affected:
            issue_logger.record(
                entity_type="row", 
                row=idx,
                column=None,
                value=_format_row_sample(df.loc[idx].to_dict()),
                issue_type="duplicate",
                rule="row_deduplication",
            )

    def _log_duplicate_changes(duplicated_mask):
        if not change_logger:
            return

        for idx in df.index[duplicated_mask]:
            change_logger.record(
                entity_type="row",
                row=idx,
                column=None,
                old=_format_row_sample(df.loc[idx].to_dict()),
                new=None,
                issue_type="duplicate",
                rule="row_deduplication"
            )

    def _get_top_duplicate_rows():
        cols = subset if subset is not None else list(df.columns)
        counts = df.groupby(cols, dropna=False).size().reset_index(name="occurrences")
        counts = counts[counts["occurrences"] > 1].sort_values("occurrences", ascending=False)

        duplicates = []
        for _, row in counts.head(2).iterrows():
            duplicates.append({
                "headers": cols,
                "row": {col: row[col] for col in cols},
                "occurrences": int(row["occurrences"])
            })

        return duplicates

    def _build_report(affected, duplicate_ratio):
        duplicate_count = len(affected)

        report = {
            "issue": "duplicate_rows",
            "columns_used": subset or "all_columns",
            "total_rows": len(df),
            "duplicate_rows": duplicate_count,
            "affected": affected,
            "percentage_of_dataset": duplicate_ratio,
            "top_duplicate_rows": _get_top_duplicate_rows(),
            "action_taken": ("dropped" if apply else "flagged"),
            "status": ("auto-resolved" if apply else "requires review")
        }

        if duplicate_ratio > 0.05:
            report["severity"] = "high"
        elif duplicate_ratio > 0.01:
            report["severity"] = "medium"
        else:
            report["severity"] = "low"

        return report

    duplicated_mask, affected, duplicate_ratio = _detect_duplicates()
    report = _build_report(affected, duplicate_ratio)

    if apply:
        _log_duplicate_changes(duplicated_mask)
    else:
        _log_duplicate_issues(affected)

    report = _build_report(affected, duplicate_ratio)

    if apply:
        df = df[~duplicated_mask].reset_index(drop=True)

    return df, report


def analyse_rows(df, apply1=False, apply2=False, issue_logger=None, change_logger=None):
    logger.info("Row analysis started")

    try:
        df, dedupe_report = dedupe_rows(df, apply=apply1, issue_logger=issue_logger, change_logger=change_logger, subset=None)
        logger.info("Deduplication completed")

    except Exception:
        logger.exception("Deduplication failed")
        raise

    try:
        df, cell_report = analyze_text_quality(df, apply=apply2, issue_logger=issue_logger, change_logger=change_logger)
        logger.info("Row standardisation completed")
     
    except Exception:
        logger.exception("Row standardisation failed")
        raise

    return df, dedupe_report, cell_report


