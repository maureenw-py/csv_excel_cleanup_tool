import argparse, logging, inspect
from openpyxl.utils import get_column_letter
import pandas as pd
from collections import defaultdict

def parse_args():
    """
    Example usage of fill args:
    'python script.py data.csv --fill age=0 fare=0'

    Example usage of outlier solution args:
    python cleaner.py data.xlsx -fo -oa impute -i median
    python cleaner.py data.xlsx -fo -oa delete

    Example usage of missing fill args:
    python script.py --fill age=0 fare=0
    """
    parser = argparse.ArgumentParser(description="CSV and Excel Data Cleaner & Report Generator")
    parser.add_argument("file", help="Target file for data cleaning")

    parser.add_argument("--correct_data_types", "-cdt", action="store_true", help="Apply data type correction to dataset.")
    parser.add_argument("--normalize_headers", "-n", action="store_true", help="Apply header normalization to dataset.")

    parser.add_argument("--dedupe", "-dd", action="store_true", help="Apply deduplication to dataset.")
    parser.add_argument("--cell_norm", "-cn", action="store_true", help="Normalise cell .")

    parser.add_argument("--drop_missing", "-d", action="store_true", help="Drop dataset rows with a high percentage of missing values.")
    parser.add_argument("--fill", "-f", nargs="*", help="Columns and fill values in format col=value (e.g. age=0 fare=0)")

    parser.add_argument("--fix_outliers", "-fo", action="store_true", help="Fix outliers.")
    parser.add_argument("--outlier_action", "-oa", choices=["delete", "cap", "impute"], help="Outlier treatment.")
    parser.add_argument("--outlier_impute", "-i", choices=["mean", "median", "mode"], help="Outlier imputation strategy.")


    return parser.parse_args()


def parse_fill_args(fill_args):
    if not fill_args:
        return None  
    
    fill_dict = {}

    for item in fill_args:
        if "=" not in item:
            raise ValueError(f"Invalid format: {item}. Use col=value")

        col, value = item.split("=", 1)

        if value.isdigit():
            value = int(value)
        else:
            try:
                value = float(value)
            except ValueError:
                pass

        fill_dict[col] = value

    return fill_dict


def validate_outlier_args(args):
    if args.fix_outliers and not args.outlier_action:
        raise ValueError("Outlier action required.")

    if args.outlier_action == "impute" and not args.outlier_impute:
        raise ValueError("Outlier imputation strategy required.")


def setup_logging(log_file="cleaner.log"):
    logger = logging.getLogger() 
    logger.setLevel(logging.INFO)

    if logger.handlers:
        return logger

    console = logging.StreamHandler()
    file_handler = logging.FileHandler(log_file, mode="w", encoding="utf-8")

    formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M"
    )

    console.setFormatter(formatter)
    file_handler.setFormatter(formatter)

    logger.addHandler(console)
    logger.addHandler(file_handler)

    return logger


class EventLogger:

    def __init__(self, sheet_name, headers, start_row=1, start_col=1):
        self.sheet_name = sheet_name
        self.start_row = start_row
        self.start_col = start_col
        self.events = []
        self._counter = 0

        self.original_headers = headers
        self.column_positions = {col: i for i, col in enumerate(headers)}

        self.header_map = {}


    def has_events(self):
        return bool(self.events)


    def _next_id(self):
        self._counter += 1
        return f"EVT-{self._counter:06d}"


    def _excel_row(self, df_row):
        return df_row + self.start_row + 1


    def _excel_column(self, col_name):
        original_name = self.header_map.get(col_name, col_name)
        idx = self.column_positions[original_name]
        return get_column_letter(self.start_col + idx)


    def _build_metadata(self, entity_type, row=None, column=None):

        excel_row = None
        excel_column = None
        cell = None

        if row is not None:
            excel_row = self._excel_row(row)

        if column is not None:
            excel_column = self._excel_column(column)

        if excel_column:
            cell = (f"{excel_column}{excel_row}" if excel_row is not None else excel_column)

        return {
            "row": excel_row,
            "column": excel_column,
            "column_name": column if column is not None else entity_type.capitalize(),
            "cell": cell,
            "function": (inspect.currentframe().f_back.f_back.f_back.f_code.co_name)
        }


class IssueLogger(EventLogger):


    def record(self, entity_type, value, issue_type, rule, row=None, column=None):

        metadata = self._build_metadata(entity_type, row, column)

        self.events.append({
            "event_id": self._next_id(),
            "event_type": "issue",
            "entity_type": entity_type,
            "value": value,
            "issue_type": issue_type,
            "rule": rule,
            **metadata
        })


class ChangeLogger(EventLogger):


    def record(self, entity_type, old, new, issue_type, rule, row=None, column=None, auto_resolved=True):

        metadata = self._build_metadata(entity_type, row, column)

        self.events.append({
            "event_id": self._next_id(),
            "event_type": "change",
            "entity_type": entity_type,
            "old_value": old,
            "new_value": new,
            "issue_type": issue_type,
            "rule": rule,
            "auto_resolved": auto_resolved,
            **metadata
        })


def get_change_log_context(events):

    if not events:
        return None

    grouped = defaultdict(list)
    for event in events:
        key = (event["issue_type"], event["rule"])
        grouped[key].append(event)

    rows = []
    for group_events in grouped.values():
        ex = group_events[0]
        affected_columns = sorted({e["column_name"] for e in group_events})
        rows.append({
            "issue_type":        ex["issue_type"].replace("_", " ").title(),
            "rule":              ex["rule"].replace("_", " ").capitalize(),
            "columns_affected":  affected_columns,
            "rows_affected":     len(group_events),
            "example_before":    ex["old_value"],
            "example_after":     ex["new_value"],
        })

    return {
        "has_changes":      True,
        "total_changes":    len(events),
        "groups_count":     len(rows),
        "columns_affected": len({e["column_name"] for e in events}),
        "rows":             rows,
    }


def get_issues_context(events):

    if not events:
        return None

    grouped = defaultdict(lambda: {
        "count": 0,
        "cells": [],
        "rows": []
    })

    for event in events:

        issue_type = event["issue_type"].replace("_", " ").title()

        rule = (
            event["rule"]
            if event["rule"] == "IQR"
            else event["rule"].replace("_", " ").capitalize()
        )

        key = (issue_type, rule)

        grouped[key]["count"] += 1

        if event.get("cell"):
            grouped[key]["cells"].append(event["cell"])

        if event.get("row") is not None:
            grouped[key]["rows"].append(event["row"])
    rows = []

    for (issue_type, rule), data in grouped.items():

        rows.append({
            "issue_type": issue_type,
            "rule": rule,
            "total_count": data["count"],
            "sample_cells": data["cells"][:4],
            "sample_rows": data["rows"][:4]
        })

    rows.sort(
        key=lambda r: r["total_count"],
        reverse=True
    )

    columns_affected = len({
        e["column_name"]
        for e in events
        if e.get("column_name")
    })

    return {
        "has_issues": bool(events),
        "total_issues": len(events),
        "columns_affected": columns_affected,
        "rows": rows,
    }


def _prepare_summary_rows(rows, exclude=None):
    exclude = exclude or set()
    return [
        {
            key.replace("_", " ").title(): value
            for key, value in row.items()
            if key not in exclude
        }
        for row in rows
    ]


def _format_issue_label(value):
    if not value:
        return ""
    return str(value).replace("_", " ").title()


def _build_change_log_table(change_logs):

    rows = []

    for sheet_name, events in change_logs.items():

        for event in events:

            rows.append({
                "sheet name": sheet_name,
                "issue": _format_issue_label(event.get("issue_type")),
                "cell reference": event.get("cell") or "",
                "row": event.get("row") or "",
                "rule": _format_issue_label(event.get("rule")),
                "old value": event.get("old_value"),
                "new value": event.get("new_value")
            })

    return pd.DataFrame(rows)


def _build_issue_log_table(issue_logs):

    rows = []

    for sheet_name, events in issue_logs.items():

        for event in events:

            rows.append({
                "sheet name": sheet_name,
                "issue": _format_issue_label(event.get("issue_type")),
                "cell reference": event.get("cell") or "",
                "row": event.get("row") or "",
                "value": event.get("value")
            })

    return pd.DataFrame(rows)
