RECOMMENDATION_SCHEMA = {
    "header_renaming": {
        "issue_name": "Non-Standard Headers",
        "severity": "low",
        "recommendation": "Use clear Excel-safe column names across all files to make reporting and analysis easier.",
    },

    "deduplication": {
        "issue_name": "Duplicate Records",
        "recommendation": "Identify why duplicate rows are being created (broken exports, copy-paste errors etc.) and update the process to prevent the same record from being entered more than once.",
    },

    "casing_whitespace": {
        "issue_name": "Poor Text Quality",
        "severity": "low",
        "recommendation": "Apply consistent text formatting to avoid differences caused by extra spaces or inconsistent capitalisation.",
    },

    "type_correction": {
        "issue_name": "Incorrect data type",
        "severity": "medium",
        "recommendation": "Review the source file and ensure numbers, dates and text values are stored using the correct Excel data type.",
    },

    "format_validation": {
        "issue_name": "Invalid format",
        "severity": "medium",
        "recommendation": "Add input checks or drop-down lists to ensure values are entered in the expected format.",
    },

    "sparse_constant": {
        "issue_name": "Sparse/Constant column(s)",
        "severity": "low",
        "recommendation": "Review whether these columns are still needed and remove them if they are no longer being used.",
    },

    "mixed_type": {
        "issue_name": "Mixed Data Type Column",
        "severity": "medium",
        "recommendation": "Ensure each column contains only one type of information and correct any values that do not match the intended format.",
    },

    "missing_data": {
        "issue_name": "Missing data",
        "recommendation": "Review why information is being left blank and introduce checks to ensure required fields are completed.",
    },

    "single_column": {
        "issue_name": "Single Column Validation Failure",
        "recommendation": "Review the flagged values and update data entry controls to prevent invalid entries in the affected column.",
    },

    "across_column": {
        "issue_name": "Across Column Validation Failure",
        "recommendation": "Review the flagged records and ensure related columns remain consistent with the underlying business rules.",
    },

    "outliers": {
        "issue_name": "Statistical Outliers",
        "recommendation": "Review the flagged values to confirm they are valid before using them in reports or business decisions.",
    }
}


FINDING_KEYS = {
    "header_renaming",
    "deduplication",
    "casing_whitespace",
    "type_correction",
    "format_validation",
    "sparse_constant",
    "mixed_type",
    "missing_data",
    "validation",
    "outliers",
}


def get_severity(reports):

    severities = []

    def collect(obj):

        if isinstance(obj, dict):

            severity = obj.get("severity")

            if severity in {"high", "medium", "low"}:
                severities.append(severity)

            for value in obj.values():
                collect(value)

        elif isinstance(obj, (list, tuple)):
            for item in obj:
                collect(item)

    collect(reports)

    if not severities:
        return "low"

    high_count = severities.count("high")
    medium_count = severities.count("medium")

    if high_count >= 1:
        return "high"

    if high_count == 1 or medium_count > 1:
        return "medium"

    return "low"


def get_status(report):
    return (report.get("status") or report.get("column_summary", {}).get("status"))


def get_affected(report):
    return (report.get("affected") or report.get("column_summary", {}).get("affected", []))


def normalize_reports(issue_type, issue_data, audit_results):

    if not issue_data or (issue_type == "deduplication" and issue_data["duplicate_rows"] == 0):
        return {}
    
    if issue_data.get("percentage_of_dataset", 1) == 0:
        return {}
    
    if issue_type == "validation":
        normalized = {}
        single_column_reports = list(issue_data.get("single_column", {}).values())
        across_column_reports = list(issue_data.get("across_column", {}).values())
        if single_column_reports:
            normalized["single_column"] = single_column_reports
        if across_column_reports:
            normalized["across_column"] = across_column_reports
        return normalized

    if issue_type in {"type_correction", "format_validation", "sparse_constant", "mixed_type"}:
        return {issue_type: list(issue_data.values())}

    if issue_type == "outliers":
        if isinstance(issue_data, dict):
            reports = []
            for v in issue_data.values():
                if isinstance(v, list):
                    reports.extend(v)
                elif isinstance(v, dict):
                    reports.append(v)
        elif isinstance(issue_data, list):
            reports = issue_data
        else:
            return {}

        if not reports:
            return {}

        if audit_results.get("fixed_outliers"):
            for report in reports:
                report["status"] = "auto-resolved"

        return {"outliers": reports}

    if isinstance(issue_data, dict):
        return {issue_type: [issue_data]}

    if isinstance(issue_data, list):
        return {issue_type: issue_data}

    return {}


def summarise_reports(reports):

    valid_reports = [r for r in reports if isinstance(r, dict)]

    if not valid_reports:
        return None

    statuses = []
    affected = set()

    for report in valid_reports:
        status = get_status(report)
        if status:
            statuses.append(status)
        affected.update(get_affected(report))

    if not statuses:
        return None

    final_status = (
        "auto-resolved"
        if all(s == "auto-resolved" for s in statuses)
        else "requires review"
    )

    return {
        "status": final_status,
        "affected": list(affected),
    }


def extract_findings(audit_results):

    findings = []

    for issue_type, issue_data in audit_results.items():

        if issue_type not in FINDING_KEYS:
            continue

        normalized_groups = normalize_reports(issue_type, issue_data, audit_results)
    
        if not normalized_groups:
            continue

        for finding_type, reports in normalized_groups.items():

            valid_reports = [r for r in reports if isinstance(r, dict)]

            if not valid_reports:
                continue
            
            summary = summarise_reports(valid_reports)


            if summary is None:
                continue

            schema = RECOMMENDATION_SCHEMA[finding_type]

            findings.append({
                "issue": schema["issue_name"],
                "severity": schema.get("severity", get_severity(valid_reports)),
                "status": summary["status"],
                "affected": summary["affected"],
                "recommendation": schema.get("recommendation", ""),
            })

    return sorted(findings, key=finding_rank)


def finding_rank(finding):
    status_rank = {"requires review": 0, "auto-resolved": 1}
    severity_rank = {"high": 0, "medium": 1, "low": 2}
    return (
        status_rank.get(finding["status"], 99),
        severity_rank.get(finding["severity"], 99),
    )