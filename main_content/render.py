from datetime import datetime
from jinja2 import Environment, FileSystemLoader
import os, docraptor, logging, re
from util import get_change_log_context, get_issues_context
from findings import extract_findings
from datetime import date
import pandas as pd
import yaml


today = date.today().strftime("%d/%m/%Y")
logger = logging.getLogger(__name__)
api_key = os.environ.get("API_KEY")
env = Environment(loader=FileSystemLoader('templates'))

ISSUE_LABELS = {
    "missing_data": "Missing Data",
    "validation": "Invalid Data",
    "deduplication": "Duplicate Records",
    "header_renaming": "Non-Standard Headers",
    "casing_whitespace": "Poor Text Quality",
    "type_correction": "Incorrect Data Type",
    "format_validation": "Invalid Format",
    "sparse_constant": "Sparse/Constant Columns",
    "mixed_type": "Mixed Data Type Column",
    "outliers": "Statistical Outliers"
}


def plot_to_inline_svg(path):
    if not path or not os.path.exists(path):
        return None

    with open(path, "r", encoding="utf-8") as f:
        svg = f.read()

    svg = re.sub(r'(<svg[^>]*)\s+width="[^"]*"', r'\1', svg)
    svg = re.sub(r'(<svg[^>]*)\s+height="[^"]*"', r'\1', svg)
    svg = re.sub(r'(<svg[^>]*)', r'\1 width="100%" height="auto"', svg)

    return svg


def make_json_safe(obj):

    if isinstance(obj, pd.Timestamp):
        return obj.isoformat()

    if isinstance(obj, dict):
        return {k: make_json_safe(v) for k, v in obj.items()}

    if isinstance(obj, (list, tuple)):
        return [make_json_safe(v) for v in obj]

    return obj


def create_pdf_report(full_report, name, args, issue_logs, change_logs, yaml_config=None):
    config = load_yaml_config(yaml_config) if yaml_config else {}
    html_content = render_report(full_report, args, issue_logs, change_logs, config)

    output_filename = f"{name}_audit_report"

    os.makedirs("pdf_reports", exist_ok=True)
    output_path = os.path.join("pdf_reports", output_filename)

    try:
        doc_api = docraptor.DocApi()
        doc_api.api_client.configuration.username = api_key
    except Exception as e:
        logger.info(f"Could not configure DocRaptor: {e}")

    try:
        response = doc_api.create_doc({
            "test": True,
            "document_content": html_content,
            "name": output_filename,
            "document_type": "pdf",
            "javascript": False,
            "prince_options": {
                "media": "print",
            }
        })
    except Exception as e:
        logger.info(f"Could not get response from DocRaptor: {e}")
        raise

    with open(output_path, "wb") as f:
        f.write(response)

    return output_filename


def load_yaml_config(yaml_path):
    with open(yaml_path, 'r') as f:
        return yaml.safe_load(f)


def render_report(full_report, args, issue_logs, change_logs, config):

    with open("styles.css") as f:
        css_content = f.read()

    template = env.get_template("master_template.html")

    structure = build_report_structure(full_report, args, issue_logs, change_logs, config)
    structure = assign_numbers(structure)

    toc = generate_toc(structure)

    body_content = render_nodes(structure)

    cover_data = config.get("cover_page", {})

    return template.render(
        css_content=css_content, 
        cover_page=generate_cover_page(cover_data.get("client_name", ""), cover_data.get("dataset_name", "")),
        table_of_contents=toc,
        body_content=body_content
    )


def build_report_structure(full_report, args, issue_logs=None, change_logs=None, config=None):

    config = config or {}

    structure = []

    if len(full_report["sheets"]) > 1:
        structure.append({
            "title": "Report Overview",
            "id": "executive-summary",
            "renderer": generate_report_overview,
            "meta": {
                "full_report": full_report,
                "summary_text": config.get("report_overview", {}).get("summary", "")
            },
            "children": []
        })

    structure.append({
        "title": "Scope & Methodology",
        "id": "scope-methodology",
        "renderer": generate_methodology,
        "meta": {},
        "children": []
    })

    for sheet_index, sheet in enumerate(full_report["sheets"], start=1):

        reports = sheet.get("reports", {})
        name = sheet.get("name", {})
        sheet_config = next((s for s in config.get("sheets", []) if s.get("name") == name), {})

        sheet_node = {
            "title": f'Sheet: {name}',
            "id": f'sheet-{sheet_index}-sheet-overview',
            "renderer": None,
            "meta": {},
            "children": []
        }

        sheet_node["children"].append({
            "title": f'{name} Overview',
            "id": f'sheet-{sheet_index}-sheet-overview',
            "renderer": generate_sheet_overview,
            "meta": {
                "sheet": sheet,
                "summary_text": sheet_config.get("summary", "")
            },
            "children": []
        })

        cleaning_reports = [
            reports.get("header_renaming"),
            reports.get("deduplication"),
            reports.get("casing_whitespace"),
            reports.get("type_correction")
        ]

        if any(r is not None for r in cleaning_reports):

            cleaning_node = {
                "title": "Data Cleaning",
                "id": f'sheet-{sheet_index}-cleaning',
                "renderer": render_cleaning_section,
                "meta": {
                    "reports": reports,
                    "sheet_index": sheet_index
                },
                "children": [
                    {
                        "title": " Header Standardisation",
                        "id": f'sheet-{sheet_index}-schema-standardisation',
                        "renderer": render_header_standardisation,
                        "meta": {
                            "report": reports.get("header_renaming"),
                            "sheet_index": sheet_index
                        },
                        "children": []
                    },
                    {
                        "title": " Duplicate Records",
                        "id": f'sheet-{sheet_index}-duplicate-records',
                        "renderer": render_duplicate_records,
                        "meta": {
                            "report": reports.get("deduplication"),
                            "sheet_index": sheet_index
                        },
                        "children": []
                    },
                    {
                        "title": " Text Quality",
                        "id": f'sheet-{sheet_index}-cell-normalisation',
                        "renderer": render_cell_normalization,
                        "meta": {
                            "report": reports.get("casing_whitespace"),
                            "sheet_index": sheet_index
                        },
                        "children": []
                    },
                    {
                        "title": " Data Type Corrections",
                        "id": f'sheet-{sheet_index}-type-corrections',
                        "renderer": render_type_corrections,
                        "meta": {
                            "report": reports.get("type_correction"),
                            "sheet_index": sheet_index
                        },
                        "children": []
                    }
                ]
            }

            sheet_node["children"].append(cleaning_node)

        quality_reports = [
            reports.get("format_validation"),
            reports.get("sparse_constant"),
            reports.get("mixed_type"),
            reports.get("missing_data"),
            reports.get("filled_in"),
            reports.get("validation")
        ]

        if any(r is not None for r in quality_reports):

            quality_children = [
                {
                    "title": " Format & Pattern Correction",
                    "id": f'sheet-{sheet_index}-format-validation',
                    "renderer": render_format_validation,
                    "meta": {
                        "report": reports.get("format_validation"),
                        "sheet_index": sheet_index
                    },
                    "children": []
                },
                {
                    "title": " Data Structure Review",
                    "id": f'sheet-{sheet_index}-structural-anomalies',
                    "renderer": render_structural_anomalies,
                    "meta": {
                        "sparse_constant": reports.get("sparse_constant"),
                        "mixed_type": reports.get("mixed_type"),
                        "sheet_index": sheet_index
                    },
                    "children": []
                },
                {
                    "title": " Missing Data",
                    "id": f'sheet-{sheet_index}-missing-data',
                    "renderer": render_missing_data,
                    "meta": {
                        "missing_data": reports.get("missing_data"),
                        "filled_in": reports.get("filled_in"),
                        "sheet_index": sheet_index
                    },
                    "children": []
                },
                {
                    "title": " Logic Validation",
                    "id": f'sheet-{sheet_index}-business-rule-validation',
                    "renderer": render_validation_rules,
                    "meta": {
                        "report": reports.get("validation"),
                        "sheet_index": sheet_index
                    },
                    "children": []
                }
            ]

            quality_node = {
                "title": "Data Quality Assessment",
                "id": f'sheet-{sheet_index}-quality',
                "renderer": render_quality_section,
                "meta": {
                    "reports": reports,
                    "sheet_index": sheet_index
                },
                "children": quality_children
            }     

            sheet_node["children"].append(quality_node)  
    

        if reports.get("outliers") is not None:

            outlier_children = [
                    {
                        "title": " Outliers Identified",
                        "id": f'sheet-{sheet_index}-outliers-identified',
                        "renderer": render_outliers_identified,
                        "meta": {
                            "reports": reports,
                            "sheet_index": sheet_index
                        },
                        "children": []
                    }]
            
            if args.fix_outliers:
                outlier_children.insert(
                    1,
                    {
                        "title": " Outliers Corrected",
                        "id": f'sheet-{sheet_index}-outliers-corrected',
                        "renderer": render_outliers_corrected,
                        "meta": {
                            "reports": reports,
                            "sheet_index": sheet_index
                        },
                        "children": []
                    }
                )

            outlier_node = {
                "title": "Outlier Detection",
                "id": f'sheet-{sheet_index}-outliers',
                "renderer": render_outlier_section,
                "meta": {
                    "reports": reports,
                    "sheet_index": sheet_index
                },
                "children": outlier_children
            }
            
            sheet_node["children"].append(outlier_node)


        if sheet_node["children"]:
            structure.append(sheet_node)

        findings_children = []

    for sheet_index, sheet in enumerate(full_report["sheets"], start=1):

        findings_children.append({
            "title": f'{sheet["name"]} Findings',
            "id": f'findings-{sheet_index}',
            "renderer": render_findings,
            "meta": {
                "findings": extract_findings(sheet.get("reports", {}))
            },
            "children": []
        })

    structure.append({ 
        "title": "Findings & Recommendations",
        "id": "findings-recommendations",
        "renderer": generate_findings,
        "meta": {
            "full_report": full_report
        },
        "children": findings_children
    })

    appendix_children = []

    all_sheets = list(
        dict.fromkeys(
            list((issue_logs or {}).keys())
            + list((change_logs or {}).keys())
        )
    )

    for sheet_index, sheet_name in enumerate(all_sheets, start=1):

        appendix_children.append({
            "title": f"{sheet_name} Appendix",
            "id": f'appendix-{sheet_index}',
            "renderer": render_appendix_tables,
            "meta": {
                "issue_events": (issue_logs or {}).get(sheet_name, []),
                "change_events": (change_logs or {}).get(sheet_name, [])
            },
            "children": []
        })

    structure.append({
        "title": "Appendix",
        "id": "appendix",
        "renderer": generate_appendix,
        "meta": {
            "issue_logs": issue_logs,
            "change_logs": change_logs
        },
        "children": appendix_children
    })

    assign_section_numbers(structure)

    return structure


def assign_section_numbers(nodes, prefix=""):

    for index, node in enumerate(nodes, start=1):

        number = f"{prefix}.{index}" if prefix else str(index)

        node["number"] = number

        children = node.get("children", [])

        if children:
            assign_section_numbers(children, number)


def assign_numbers(nodes, prefix=""):

    for index, node in enumerate(nodes, start=1):

        number = (f"{prefix}.{index}" if prefix else str(index))
        node["number"] = number

        assign_numbers(node.get("children", []), number)

    return nodes


def render_nodes(nodes):
    rendered = []

    for node in nodes:
        renderer = node.get("renderer")
        children = node.get("children", [])

        if children:
            parent_html = renderer(node) if renderer else ""
            children_html = render_nodes(children)
            rendered.append(f'<div class="section-group">{parent_html}{children_html}</div>')
        else:
            if renderer:
                rendered.append(renderer(node))

    return "".join(rendered)


def generate_cover_page(client_name="", dataset_name=""):
    template = env.get_template("cover_page.html")
    return template.render(client_name=client_name, dataset_name=dataset_name, report_date=today)


def generate_toc(structure):
    template = env.get_template("toc.html")

    return template.render(structure=structure)


def get_dataset_pcts(reports):

    dataset_pcts = {}

    SIMPLE_REPORTS = {
        "header_renaming",
        "deduplication",
        "casing_whitespace",
        "type_correction",
        "format_validation",
        "sparse_constant",
        "mixed_type",
        "outliers"
    }
    def _extract_pct(report):

        if not report:
            return None

        percentages = []

        if isinstance(report, dict):

            pct = report.get("percentage_of_dataset")
            if pct is not None:
                percentages.append(float(pct))

            for value in report.values():

                if isinstance(value, dict):
                    pct = value.get("percentage_of_dataset")

                    if pct is not None:
                        percentages.append(float(pct))

                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, dict):
                            pct = item.get("percentage_of_dataset")

                            if pct is not None:
                                percentages.append(float(pct))

        if not percentages:
            return None

        return sum(percentages) / len(percentages)
    

    for issue, report in reports.items():

        if issue not in {
            *SIMPLE_REPORTS,
            "missing_data",
            "validation"
        }:
            continue


        if issue in SIMPLE_REPORTS:
            pct = _extract_pct(report)

            if pct and pct > 0:
                dataset_pcts[issue] = pct


        elif issue == "missing_data":

            pct = (report.get("dataset_summary", {}).get("percentage_of_dataset"))

            if pct and pct > 0:
                dataset_pcts[issue] = pct


        elif issue == "validation":

            single_pct = _extract_pct(report.get("single_column"))
            across_pct = _extract_pct(report.get("across_column"))

            combined_pct = max(
                single_pct or 0,
                across_pct or 0
            )

            if combined_pct > 0:
                dataset_pcts[issue] = combined_pct


    return dataset_pcts


def get_health_score(dataset_pcts):

    HIGH_SEVERITY = {
        "missing_data",
        "deduplication",
        "outliers",
        "validation"
    }

    MEDIUM_SEVERITY = {
        "mixed_type",
        "type_correction",
        "format_validation"
    }

    LOW_SEVERITY = {
        "header_renaming",
        "casing_whitespace",
        "sparse_constant"
    }

    HIGH_WEIGHT = 0.75
    MEDIUM_WEIGHT = 0.50
    LOW_WEIGHT = 0.25

    weighted_penalty = 0.0

    for issue, pct in dataset_pcts.items():

        if pct <= 0:
            continue

        if issue in HIGH_SEVERITY:
            weight = HIGH_WEIGHT
        elif issue in MEDIUM_SEVERITY:
            weight = MEDIUM_WEIGHT
        elif issue in LOW_SEVERITY:
            weight = LOW_WEIGHT
        else:
            weight = LOW_WEIGHT

        weighted_penalty += weight * pct * 100

    health_score = max(0.0, 100.0 - min(100.0, weighted_penalty))

    return round(health_score, 2)


def _pct_fill_class(pct):
    if pct < 0.05:
        return "is-ok"
    elif pct < 0.15:
        return "is-warn"
    else:
        return "is-danger"


def _health_class(score):
    if score >= 75:
        return "is-ok"
    if score >= 50:
        return "is-warn"
    return "is-danger"


def _health_badge_class(score):
    if score >= 75:
        return "badge--ok"
    if score >= 50:
        return "badge--warn"
    return "badge--danger"


def _health_label(score):
    if score >= 75:
        return "Healthy"
    if score >= 50:
        return "Moderate"
    return "Critical"


def _aggregate_pcts(all_sheet_pcts):

    totals = {}

    for sheet_pcts in all_sheet_pcts:
        for issue, pct in sheet_pcts.items():
            totals.setdefault(issue, []).append(pct)

    return {
        issue: sum(vals) / len(all_sheet_pcts)
        for issue, vals in totals.items()
    }


def _build_sheet_summary(sheet):

    pcts = get_dataset_pcts(sheet["reports"])
    score = get_health_score(pcts)

    return {
        "name": sheet["name"],
        "pcts": pcts,
        "score": score,
        "health_class": _health_class(score),
        "badge_class": _health_badge_class(score),
        "health_label": _health_label(score),
    }


def generate_report_overview(node):

    full_report = node["meta"]["full_report"]
    sheets = full_report["sheets"]
    summary_text = node["meta"].get("summary_text", "")

    if len(sheets) <= 1:
        return ""

    sheet_summaries = [
        _build_sheet_summary(sheet)
        for sheet in sheets
    ]

    overall_pcts = _aggregate_pcts(
        [sheet["pcts"] for sheet in sheet_summaries]
    )

    overall_score = get_health_score(overall_pcts)

    template = env.get_template("executive_multi.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        sheets=sheet_summaries,
        overall_pcts=overall_pcts,
        overall_score=overall_score,
        overall_health_class=_health_class(overall_score),
        overall_badge_class=_health_badge_class(overall_score),
        overall_health_label=_health_label(overall_score),
        pct_fill_class=_pct_fill_class,
        issue_labels=ISSUE_LABELS,
        summary=summary_text
    )


def generate_sheet_overview(node):

    sheet = node["meta"]["sheet"]
    summary_text = node["meta"].get("summary_text", "")

    sheet_summary = _build_sheet_summary(sheet)

    template = env.get_template("executive_single.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        sheet=sheet_summary,
        overall_pcts=sheet_summary["pcts"],
        overall_score=sheet_summary["score"],
        overall_health_class=sheet_summary["health_class"],
        overall_badge_class=sheet_summary["badge_class"],
        overall_health_label=sheet_summary["health_label"],
        pct_fill_class=_pct_fill_class,
        issue_labels=ISSUE_LABELS,
        summary=summary_text
    )


def generate_methodology(node):

    template = env.get_template("scope_methodology.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"]
    )


def render_cleaning_section(node):

    template = env.get_template("data_cleaning.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"]
    )


def render_quality_section(node):

    template = env.get_template("data_quality.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"]
    )


def render_outlier_section(node):

    template = env.get_template("outlier_section.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"]
    )


def render_stats_summary(node):

    template = env.get_template("stats_summary.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"]
    )


def render_analysis_section(node):

    template = env.get_template("analysis_section.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"]
    )


def generate_findings(node):

    template = env.get_template("findings_section.html")

    content = "".join(
        child["renderer"](child)
        for child in node["children"]
    )

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        content=content
    )


def generate_appendix(node):

    if not node["children"]:
        return ""

    template = env.get_template("appendix_section.html")

    content = "".join(
        child["renderer"](child)
        for child in node["children"]
    )

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        content=content
    )


def render_header_standardisation(node):

    template = env.get_template("header_standardisation.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        report=node["meta"]["report"]
    )


def render_duplicate_records(node):

    template = env.get_template("duplicate_records.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        report=node["meta"]["report"]
    )


def render_cell_normalization(node):

    template = env.get_template("cell_normalisation.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        report=node["meta"]["report"]
    )


def render_type_corrections(node):

    template = env.get_template("data_type_corrections.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        resolution_report=node["meta"]["report"]
    )


def render_format_validation(node):

    template = env.get_template("format_validation.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        normalised_report=node["meta"]["report"]
    )


def render_structural_anomalies(node):

    template = env.get_template("structural_anomalies.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        sparse_constant_report=node["meta"]["sparse_constant"],
        mixed_type_report=node["meta"]["mixed_type"]
    )


def render_missing_data(node):

    template = env.get_template("missing_data.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        missing_report=node["meta"]["missing_data"],
        filled_in_report=node["meta"]["filled_in"]
    )


def render_validation_rules(node):

    template = env.get_template("validation_rules.html")

    validation_report = make_json_safe(node["meta"]["report"])

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        validation_report=validation_report
    )


def render_outlier_methodology(node):

    reports = node["meta"]["reports"]

    template = env.get_template("outlier_methodology.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        method=reports.get("method", {}),
        report=reports.get("outliers", {})
    )


def render_outliers_identified(node):

    reports = node["meta"]["reports"]

    plots = reports.get("outlier_plots", {})

    encoded_plots = {
        key: plot_to_inline_svg(path)
        for key, path in (plots or {}).items()
    }

    template = env.get_template("outliers_identified.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        report=reports.get("outliers", {}),
        plots=encoded_plots
    )


def render_outliers_corrected(node):

    reports = node["meta"]["reports"]

    fixed = reports.get("fixed_outliers", {})

    if not fixed:
        return ""

    template = env.get_template("outliers_corrected.html")

    plots_before = {
        key: plot_to_inline_svg(path)
        for key, path in (
            reports.get("outlier_plots", {}) or {}
        ).items()
    }

    plots_after = {
        key: plot_to_inline_svg(path)
        for key, path in (
            reports.get("fixed_o_plots", {}) or {}
        ).items()
    }

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        fixed_stat=fixed,
        plots_before=plots_before,
        plots_after=plots_after
    )


def render_findings(node):

    template = env.get_template("findings_recommendations.html")

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        findings=node["meta"]["findings"]
    )


def render_appendix_tables(node):

    template = env.get_template("appendix_tables.html")

    issues_context = get_issues_context(
        node["meta"]["issue_events"]
    )

    change_context = get_change_log_context(
        node["meta"]["change_events"]
    )

    return template.render(
        number=node["number"],
        title=node["title"],
        section_id=node["id"],
        issues_context=issues_context,
        change_context=change_context
    )