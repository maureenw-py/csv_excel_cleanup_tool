from openpyxl import load_workbook
from util import parse_args, parse_fill_args, setup_logging, ChangeLogger, IssueLogger
from pathlib import Path
from input_output import read_file, write_file
from check_headers import clean_all_headers
from check_rows import analyse_rows
from missing import analyze_all_missing_data
from validation import validate_all_columns
from outliers import detect_all_outliers, fix_outliers
from correct_data_types import correct_all_data_types
from findings import extract_findings
from render import create_pdf_report
import pandas as pd

args = parse_args()
logger = setup_logging()

METHOD = "iqr"


def main(args):

    target_file = args.file
    fill_dict = parse_fill_args(args.fill)

    name = Path(target_file).stem

    sheets, suffix, input_path = read_file(target_file)
    csv_sheet = None
    wb = load_workbook_if_excel(suffix, input_path)

    if wb is None:
        csv_sheet = load_csv_if_csv(suffix, input_path)

    full_report = initialize_report(target_file)

    cleaned_sheets = {}
    change_logs = {}
    issue_logs = {}

    for sheet_name, df in sheets.items():

        (cleaned_df, sheet_report, sheet_issues, sheet_changes) = process_sheet(sheet_name, df, wb, csv_sheet, args, fill_dict)

        full_report["sheets"].append(sheet_report)
        cleaned_sheets[sheet_name] = cleaned_df

        if sheet_issues:
            issue_logs[sheet_name] = sheet_issues

        if sheet_changes:
            change_logs[sheet_name] = sheet_changes

    build_outputs(full_report, cleaned_sheets, suffix, input_path, name, issue_logs, change_logs, args)


def load_workbook_if_excel(suffix, input_path):
    if suffix in {".xlsx", ".xls", ".xlsm"}:
        return load_workbook(input_path, data_only=True)
    return None


def load_csv_if_csv(suffix, input_path):
    if suffix == ".csv":
        return pd.read_csv(input_path, dtype=object, keep_default_na=False)
    return None


def initialize_report(target_file):
    return {
        "file_name": target_file,
        "sheets": []
    }


def run_cleaning_pipeline(df, ws, csv_sheet, args, fill_dict, issue_logger, change_logger):

    reports = {}
    original_headers = list(df.columns)

    df, header_report = clean_all_headers(df, apply=args.normalize_headers, issue_logger=issue_logger,change_logger=change_logger)

    normalized_headers = list(df.columns)

    header_mapping = dict(zip(normalized_headers, original_headers))

    issue_logger.header_map.update(header_mapping)
    change_logger.header_map.update(header_mapping)

    df, dedupe_report, cell_report = analyse_rows(df, apply1=args.dedupe, apply2=args.cell_norm, issue_logger=issue_logger,change_logger=change_logger)

    (df, resolution_report, normalised_report, sparse_constant_report, mixed_type_report) = correct_all_data_types(df, ws, csv_sheet, apply=args.correct_data_types, issue_logger=issue_logger, change_logger=change_logger)
    df, missing_report, filled_in_report = analyze_all_missing_data(df, fill_dict, apply=args.drop_missing, issue_logger=issue_logger, change_logger=change_logger)

    validation_report = validate_all_columns(df, issue_logger=issue_logger)
    (outlier_report, o_plots) = detect_all_outliers(df, method=METHOD, issue_logger=issue_logger)

    reports.update({
        "header_renaming": header_report,
        "deduplication": dedupe_report,
        "casing_whitespace": cell_report,
        "type_correction": resolution_report,
        "format_validation": normalised_report,
        "sparse_constant": sparse_constant_report,
        "mixed_type": mixed_type_report,
        "missing_data": missing_report,
        "filled_in": filled_in_report,
        "validation": validation_report,
        "outliers": outlier_report,
        "outlier_plots": o_plots
    })

    return df, reports


def run_outlier_fix_pipeline(df, reports, args, change_logger):

    (df, fix_report, plots) = fix_outliers(df, reports.get("outliers"), args, change_logger=change_logger)

    reports.update({
        "fixed_outliers": fix_report,
        "fixed_o_plots": plots,
    })

    return df, reports


def process_sheet(sheet_name, df, wb, csv_sheet, args, fill_dict):

    headers = list(df.columns)

    change_logger = ChangeLogger(sheet_name, headers)
    issue_logger = IssueLogger(sheet_name, headers)

    ws = wb[sheet_name] if wb else None
    reports = {}

    df, reports = run_cleaning_pipeline(df, ws, csv_sheet, args, fill_dict, issue_logger, change_logger)

    if args.fix_outliers:
        df, reports = run_outlier_fix_pipeline(df, reports, args, change_logger)

    sheet_report = {
        "name": sheet_name,
        "reports": reports
    }

    try:
        sheet_report["findings"] = extract_findings(reports)
    except Exception as e:
        logger.exception(f"Findings extraction failure: {e}")
        raise

    return df, sheet_report, issue_logger.events, change_logger.events


def build_outputs(full_report, cleaned_sheets, suffix, input_path, name, issue_logs, change_logs, args):

    logger.info("Processed workbook and audit report generation started.")

    try:
        cleaned_output_path = write_file(suffix, cleaned_sheets, input_path, issue_logs=issue_logs, change_logs=change_logs)
    except Exception as e:
       logger.exception(f"Processed workbook generation failed: {e}")
       raise
    
    try:
        output_filename = create_pdf_report(full_report, name, args, issue_logs, change_logs, yaml_config="config.yaml")
    except Exception as e:
        logger.exception(f"Audit report generation failed: {e}")
        raise
    
    logger.info("Processed workbook and audit report generation completed.")

    logger.info(f"\nCleaned file written to: {cleaned_output_path}")
    logger.info(f"PDF report written to: {output_filename}")


if __name__ == '__main__':
    main(args)


"""
I built a structured data quality auditing framework that separates detection, severity scoring, and controlled remediation — designed for professional service firms that require auditability."""