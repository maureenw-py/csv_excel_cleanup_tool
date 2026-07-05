import logging, json
import pandas as pd
from pathlib import Path
from util import get_issues_context, get_change_log_context, _build_change_log_table, _build_issue_log_table, _prepare_summary_rows

logger = logging.getLogger(__name__)


def read_file(target_file): 
    input_path = Path("original_data") / target_file 
    suffix = input_path.suffix.lower()

    if suffix == ".csv":
        sheets = {"Sheet 1": pd.read_csv(input_path)}

    elif suffix in {".xlsx", ".xls", ".xlsm"}:
        sheets = pd.read_excel(input_path, sheet_name=None)

    else:
        logger.error(f"The target file is not an Excel or CSV file: {suffix}")
        raise ValueError(f"Unsupported file type: {suffix}")
    
    return sheets, suffix, input_path


def write_file(suffix, sheets, input_path, issue_logs=None, change_logs=None):
    if not sheets:
        logger.error("There is no data to write a file with")
        raise ValueError("No data provided to write to a file")

    output_dir = input_path.parent.parent / "cleaned_data"
    output_dir.mkdir(exist_ok=True)
    
    output_path = output_dir / f"{input_path.stem}_clean{input_path.suffix}"

    if suffix == ".csv":
        _write_csv(output_path, sheets)

    elif suffix in {".xlsx", ".xls", ".xlsm"}:
        _write_excel(output_path, sheets, issue_logs=issue_logs, change_logs=change_logs)

    return output_path


def _write_csv(output_path, sheets):
    if len(sheets) != 1:
        logger.error("An attempt was made to convert multiple DataFrames into a CSV file.")
        raise ValueError("CSV output supports only a single DataFrame")
    
    df = next(iter(sheets.values()))
    df.to_csv(output_path, index=False)


def load_country_codes():
    """Loads the full list of standard ISO country codes"""
    base_dir = Path(__file__).resolve().parent
    json_path = base_dir / "files" / "country_codes.json"

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    return set(data["country_codes"])


def _write_excel(output_path, sheets, issue_logs=None, change_logs=None):

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:

        for sheet_name, df in sheets.items():
            safe_name = _sanitize_sheet_name(sheet_name)
            df.to_excel(writer, sheet_name=safe_name, index=False)

        if change_logs:

            all_events = [
                {"sheet_name": sheet_name, **event}
                for sheet_name, events in change_logs.items()
                for event in events
            ]

            if all_events:

                summary_df = pd.DataFrame(all_events)

                changes_context = get_change_log_context(all_events)

                summary_rows = [
                    {"Metric": "Total Changes", "Value": changes_context["total_changes"]},
                    {"Metric": "Issue Groups", "Value": changes_context["groups_count"]},
                    {"Metric": "Columns Affected", "Value": changes_context["columns_affected"]}
                ]

                summary_table = pd.DataFrame(summary_rows)
                detail_table = _build_change_log_table(change_logs)

                sheet_name = "Changes Made"

                summary_table.to_excel(
                    writer,
                    sheet_name=sheet_name,
                    index=False,
                    startrow=0
                )

                pd.DataFrame(_prepare_summary_rows(changes_context["rows"])).to_excel(
                    writer,
                    sheet_name=sheet_name,
                    index=False,
                    startrow=len(summary_table) + 2
                )

                detail_table.to_excel(
                    writer,
                    sheet_name=sheet_name,
                    index=False,
                    startrow=len(summary_table) + len(changes_context["rows"]) + 5
                )

        if issue_logs:

            all_events = [
                {"sheet_name": sheet_name, **event}
                for sheet_name, events in issue_logs.items()
                for event in events
            ]

            if all_events:

                issues_context = get_issues_context(all_events)

                summary_rows = [
                    {"Metric": "Total Issues", "Value": issues_context["total_issues"]},
                    {"Metric": "Columns Affected", "Value": issues_context["columns_affected"]}
                ]

                summary_table = pd.DataFrame(summary_rows)
                executive_table = pd.DataFrame(
                    _prepare_summary_rows(issues_context["rows"], exclude={"sample_cells", "sample_rows"})
                )
                detail_table = _build_issue_log_table(issue_logs)

                sheet_name = "Issue List"

                summary_table.to_excel(
                    writer,
                    sheet_name=sheet_name,
                    index=False,
                    startrow=0
                )

                executive_table.to_excel(
                    writer,
                    sheet_name=sheet_name,
                    index=False,
                    startrow=len(summary_table) + 2
                )

                detail_table.to_excel(
                    writer,
                    sheet_name=sheet_name,
                    index=False,
                    startrow=len(summary_table) + len(executive_table) + 5
                )


def _sanitize_sheet_name(name):
    invalid_chars = r'[]:*?/\\'
    cleaned = "".join(c for c in name if c not in invalid_chars)
    return cleaned[:31] if cleaned else "Sheet1"