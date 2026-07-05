import logging
import pandas as pd


logger = logging.getLogger(__name__)


def normalise_headers(headers):

    normalized = []
    blank_count = 0

    for col in headers:

        if pd.isna(col) or str(col).strip() == "":
            blank_count += 1
            normalized.append(f"[BLANK_{blank_count}]")
            continue

        col = str(col)

        cleaned = (
            pd.Series([str(col)])
            .str.strip()
            .str.replace("&", "and", regex=False)
            .str.replace(r"([a-z])([A-Z])", r"\1 \2", regex=True)
            .str.replace(r"[^\w\s/-]", " ", regex=True)
            .str.replace(r"\s+", " ", regex=True)
            .str.strip()
            .iloc[0]
        )

        normalized.append(cleaned)

    return pd.Index(normalized)


def detect_bad_names(headers):
    normalized = normalise_headers(headers)

    dirty = []

    for original, proposed in zip(headers, normalized):
        original_cmp = "" if pd.isna(original) else str(original).strip()

        if original_cmp != proposed:
            dirty.append({
                "original": original,
                "proposed": proposed,
            })

    return dirty, normalized


def dedupe_headers(headers, apply=False):
 
    seen = {}
    new_headers = []
    duplicates = []

    for col in headers:
        if col in seen:
            seen[col] += 1
            new_name = f"{col}_{seen[col]}"
            duplicates.append({
                "column": col,
                "proposed": new_name,
            })
            new_headers.append(new_name)
        else:
            seen[col] = 0
            new_headers.append(col)

    report = {
        "duplicate_count": len(duplicates),
        "details": duplicates,
        "affected": list({d["column"] for d in duplicates}),
        "action_taken": "deduped" if apply and duplicates else "flagged",
        "status": "auto-resolved" if apply and duplicates else "requires review"
    }

    return new_headers, report


def clean_all_headers(df, apply=False, issue_logger=None, change_logger=None):

    logger.info("Header analysis started")

    original_headers = list(df.columns)


    def _analyze_headers():
        try:
            dirty_report, normalized_headers = detect_bad_names(original_headers)
        except Exception:
            logger.exception("Header normalization failed")
            raise

        try:
            deduped_headers, dedupe_report = dedupe_headers(normalized_headers, apply=apply)
        except Exception:
            logger.exception("Header deduplication failed")
            raise

        return dirty_report, normalized_headers, deduped_headers, dedupe_report


    def _log_formatting(dirty_report):
        if apply and change_logger:
            for item in dirty_report:
                change_logger.record(
                    entity_type="header",
                    old=item["original"],
                    new=item["proposed"],
                    issue_type="headers",
                    rule="header_normalization",
                    row=None,
                    column=None
                )
        elif not apply and issue_logger:
            for item in dirty_report:
                issue_logger.record(
                    entity_type="header",
                    value=item["original"],
                    issue_type="headers",
                    rule="header_normalization",
                    row=None,
                    column=None,
                    
                )


    def _log_duplicates(dedupe_report):
        if apply and change_logger:
            for item in dedupe_report["details"]:
                change_logger.record(
                    entity_type="header",
                    old=item["column"],
                    new=item["proposed"],
                    issue_type="duplicate",
                    rule="header_deduplication",
                    row=None,
                    column=None
                )
        elif not apply and issue_logger:
            for item in dedupe_report["details"]:
                issue_logger.record(
                    entity_type="header",
                    value=item["column"],
                    issue_type="duplicate",
                    rule="header_deduplication",
                    row=None,
                    column=None,
                    
                )


    def _build_report(dirty_report, dedupe_report):
        affected = list(
            {item["original"] for item in dirty_report} | set(dedupe_report["affected"])
        )

        df_inv_pct = round((len(affected)/len(original_headers)), 2) if affected else 0
        return {
            "formatting_count": len(dirty_report),
            "formatting_details": dirty_report,
            "duplicate_count": dedupe_report["duplicate_count"],
            "duplicate_details": dedupe_report["details"],
            "affected": affected,
            "percentage_of_dataset": df_inv_pct,
            "action_taken": ("cleaned" if apply and affected else "flagged"),
            "status": ("auto-resolved" if apply and affected else "requires review")
        }

    dirty_report, _, deduped_headers, dedupe_report = _analyze_headers()

    _log_formatting(dirty_report)
    _log_duplicates(dedupe_report)

    report = _build_report(dirty_report, dedupe_report)

    if apply:
        df.columns = deduped_headers

    logger.info("Header analysis completed")

    return df, report