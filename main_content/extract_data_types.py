from openpyxl import load_workbook
from collections import Counter
import pandas as pd


def extract_excel_types(sheet):

    column_types = {}

    for col in sheet.iter_cols(min_row=2):
        header = sheet.cell(row=1, column=col[0].column).value

        detected = []
        for cell in col:
            if cell.value is None:
                continue

            if cell.is_date:
                detected.append("date")
                continue

            fmt = cell.number_format or ""

            if "%" in fmt:
                detected.append("percentage")
            elif any(sym in fmt for sym in ["$", "£", "€", "₦"]):
                detected.append("currency")
            elif cell.data_type == "n":
                detected.append("numeric")
            elif cell.data_type == "b":
                detected.append("boolean")
            elif cell.data_type == "s":
                detected.append("text")

        if detected:
            dominant = Counter(detected).most_common(1)[0][0]
        else:
            dominant = None

        column_types[header] = dominant

    return column_types


def extract_csv_types(df):

    column_types = {}

    for col in df.columns:

        detected = []

        for value in df[col]:

            if pd.isna(value) or str(value).strip() == "":
                continue

            value = str(value).strip()

            if value.lower() in {"true", "false"}:
                detected.append("boolean")
                continue

            try:
                pd.to_datetime(value, errors="raise")
                detected.append("date")
                continue
            except:
                pass

            try:
                float(value.replace(",", "").replace("%", ""))
                if "%" in value:
                    detected.append("percentage")
                elif any(sym in value for sym in ["$", "£", "€", "₦"]):
                    detected.append("currency")
                else:
                    detected.append("numeric")
                continue
            except:
                pass

            detected.append("text")

        column_types[col] = Counter(detected).most_common(1)[0][0] if detected else None

    return column_types


def compare_types(excel_types, detected_types):
    
    report = {}

    for col, info in detected_types.items():
        excel_type = excel_types.get(col)
        detected    = info["detected_type"]
        confidence  = info.get("confidence")
        unconverted_values  = info.get("unconverted_values")

        if excel_type is None:
            continue

        acceptable = (
            (excel_type == "numeric" and detected in ["currency", "percentage", "identifier"])
            or (excel_type == "text" and detected in ["email", "url", "phone number", "postal code", "alphanumeric"])
        )

        if excel_type == detected:
            continue

        report[col] = {
            "excel_type": excel_type,
            "detected_type": detected,
            "confidence":    confidence,
            "unconverted_values": unconverted_values,
            "status": "expected_override" if acceptable else "conflict"
        }

    return report


