import re, logging, statistics
import pandas as pd
from input_output import load_country_codes
from extract_data_types import extract_excel_types, compare_types, extract_csv_types

logger = logging.getLogger(__name__)

def check_missing(series, threshold=0.2):
    missing_ratio = (
        series.isna()
        | (series.astype(str).str.strip() == "")
    ).mean()

    return missing_ratio <= threshold


def analyse_column(series):
    """Analyse a column and return a dictionary of statistical features."""
    stringified = series.astype(str)
    numeric = pd.to_numeric(series, errors="coerce")

    total_rows = len(series)
    num_categories = series.nunique(dropna=True)
    uniqueness_ratio = series.nunique(dropna=True) / total_rows

    lengths = stringified.str.len()
    length_mean = lengths.mean()
    length_std = lengths.std()

    digit_ratio = stringified.str.contains(r"\d", na=False).mean()
    numeric_pattern_ratio = stringified.str.match(r"^-?\d+(\.\d+)?$").mean()
    integer_ratio = (numeric.dropna() % 1 == 0).mean() if numeric.notna().any() else 0.0

    digit_char_ratio = (
        stringified.str.replace(r"\D", "", regex=True).str.len()
        / lengths.replace(0, 1)
    ).mean()

    letter_ratio = stringified.str.contains(r"[A-Za-z]", na=False).mean()
    whitespace_ratio = stringified.str.contains(r"\s", na=False).mean()
    contains_space = stringified.str.contains(" ", na=False).mean()

    variability_score = min(uniqueness_ratio * 2, 1)
    length_score = 1 - min(length_std / 10, 1)

    return {
        "total_rows": total_rows,
        "uniqueness_ratio": uniqueness_ratio,
        "length_mean": length_mean,
        "length_std": length_std,
        "digit_ratio": digit_ratio,
        "numeric_pattern_ratio": numeric_pattern_ratio,
        "integer_ratio": integer_ratio,
        "digit_char_ratio": digit_char_ratio,
        "letter_ratio": letter_ratio,
        "whitespace_ratio": whitespace_ratio,
        "contains_space": contains_space,
        "variability_score": variability_score,
        "length_score": length_score,
        "num_categories": num_categories
    }


def signal_regex_match(series, pattern):
    return series.astype(str).str.match(pattern).mean()


def signal_regex_contain(series, pattern):
    return series.astype(str).str.contains(pattern).mean()


def signal_length_consistency(stats):
    std = stats["length_std"]
    return 1 - min(std / 10, 1)


def signal_uniqueness(stats):
    return stats["uniqueness_ratio"]


def calc_score(signals):
    total_weight = sum(weight for weight, _ in signals)
    score = sum(weight * value for weight, value in signals) / total_weight
    return score


def detect_sparse_column(series, col, threshold, stats):
    """Detect whether a column is sparse (mostly null/zero)."""

    total_rows = stats["total_rows"]
    numeric = pd.to_numeric(series, errors="coerce")

    is_null = series.isna()
    is_zero = numeric.fillna(1) == 0 

    sparse_mask = is_null | is_zero
    sparse_ratio = sparse_mask.mean()
    sparse_count = sparse_mask.sum()

    confidence = round(sparse_ratio * 100, 2)

    return build_data_type_result(
        col,
        "sparse",
        total_rows,
        confidence,
        success_ratio=sparse_ratio,
        threshold=threshold,
        unconverted_values=total_rows - sparse_count 
    )


def check_constancy(series):
    non_null = series.dropna()

    if non_null.empty:
        return None

    unique_count = non_null.nunique()
    most_common_ratio = non_null.value_counts(normalize=True).iloc[0]
    confidence = round(most_common_ratio * 100, 2)

    if unique_count == 1:
        detected_type = "constant"
    elif most_common_ratio >= 0.95:
        detected_type = "near_constant"
    else:
        detected_type = None

    return detected_type, confidence, non_null, most_common_ratio


def detect_constant_column(series, col, threshold, stats):
    """Detect whether a column has a constant or near constant value."""

    total_rows = stats["total_rows"]
    detected_type, confidence, non_null, success_ratio = check_constancy(series)

    if detected_type is None:
        success_ratio = 0


    return build_data_type_result(
        col,
        detected_type,
        total_rows,
        confidence,
        success_ratio=success_ratio,
        threshold=threshold,
        unconverted_values=total_rows - len(non_null),
    )


def detect_id_column(series, col, threshold, stats):
    """Detect whether a column can be interpreted as an ID."""
    if not check_missing(series):
        0, None

    normalized = convert_id(series)
    originally_missing = series.isna() | (series.astype(str).str.strip() == "")
    unconverted_values = (normalized.isna() & ~originally_missing).sum()
    
    special = signal_regex_match(normalized, r"[-_/]")
    composition = statistics.mean([stats["letter_ratio"], stats["digit_ratio"], special])

    signals = [
        (0.4, signal_regex_match(normalized, r"^[A-Z]{2}-\d{4}-\d{5,6}$")),
        (0.3, signal_length_consistency(stats)),
        (0.2, signal_uniqueness(stats)),
        (0.1, composition)
    ]

    score = calc_score(signals)
    confidence = round(score * 100, 2)

    if stats["length_mean"] > 25:
        return score, None

    if stats["contains_space"] > 0.3:
        return score, None

    return score, build_data_type_result(col, "identifier", stats["total_rows"], confidence, threshold=threshold, uniqueness_ratio=stats["uniqueness_ratio"], unconverted_values=unconverted_values)


def convert_id(series):
    """
    Converts to an ID column
    If we know the desired ID format then the following can be added:
    .str.upper() or .str.lower()
    zfill().
    Removal of internal spaces .
    """
    return (
        series.astype(str)
        .str.strip()
    )


def detect_date_column(series, col, threshold, stats):
    """Detect whether a column can be interpreted as date."""
    if not check_missing(series):
        0, None

    has_year_pattern = series.astype(str).str.contains(r"\b(?:19|20)\d{2}\b").mean()

    parsed = convert_date(series)
    success_ratio = pd.Series(parsed).notna().mean()
    originally_missing = series.isna() | (series.astype(str).str.strip() == "")
    unconverted_values = (pd.Series(parsed).isna() & ~originally_missing).sum()

    signals = [
        (0.15, signal_regex_contain(series, r"[-/.]")),
        (0.15, signal_length_consistency(stats)),
        (0.20, has_year_pattern),
        (0.5, success_ratio)
    ]

    score = calc_score(signals)
    confidence = round(score * 100, 2)

    return score, build_data_type_result(col, "date", stats["total_rows"], confidence, unconverted_values=unconverted_values, success_ratio=success_ratio, threshold=threshold)


def convert_date(series):
    """
    Normalize and convert a column to a standard ISO date format (YYYY-MM-DD).
    """
    cleaned = (
        series.astype(str)
        .str.strip()
    )

    parsed = pd.to_datetime(cleaned, errors="coerce", format="mixed")

    parsed = parsed.dt.date

    return parsed


def detect_numeric_column(series, col, threshold, stats):
    """Detect whether a column can be interpreted as numeric."""

    if not check_missing(series):
        0, None

    numeric = convert_numeric(series)

    success_ratio = numeric.notna().mean()
    originally_missing = series.isna() | (series.astype(str).str.strip() == "")
    unconverted_values = (numeric.isna() & ~originally_missing).sum()

    signals = [
        (0.60, success_ratio),
        (0.20, stats["numeric_pattern_ratio"]),
        (0.10, stats["digit_ratio"]),
        (0.05, stats["variability_score"]),
        (0.05, stats["integer_ratio"]),
    ]

    score = calc_score(signals)

    confidence = round(score * 100, 2)

    return score, build_data_type_result(col, "numeric", stats["total_rows"], confidence, unconverted_values=unconverted_values, success_ratio=success_ratio, threshold=threshold)


def convert_numeric(series):
    """Converts column to numeric"""
    cleaned = (
        series.astype(str)
        .str.replace(",", "", regex=False)
        .str.strip()
    )
    return pd.to_numeric(cleaned, errors="coerce")


def detect_boolean_column(series, col, threshold, stats):
    """Detect whether a column can be interpreted as boolean."""

    if not check_missing(series):
        0, None

    parsed = convert_boolean(series)
    stringified = series.astype(str).str.lower().str.strip()

    success_ratio = parsed.notna().mean()
    originally_missing = series.isna() | (series.astype(str).str.strip() == "")
    unconverted_values = (parsed.isna() & ~originally_missing).sum()

    unique_values = stringified.dropna().unique()
    unique_count = len(unique_values)

    if unique_count == 0:
        unique_score = 0
    else:
        unique_score = min(1, 2 / unique_count)

    cardinality_ratio = unique_count / stats["total_rows"] if stats["total_rows"] else 1
    low_cardinality_score = 1 - min(cardinality_ratio * 5, 1)

    signals = [
        (0.55,success_ratio),
        (0.25, unique_score),
        (0.15, low_cardinality_score)
    ]

    score = calc_score(signals)
    confidence = round(score * 100, 2)

    if stats["num_categories"] != 2:
        return score, None

    return score, build_data_type_result(col, "boolean", stats["total_rows"], confidence, unconverted_values=unconverted_values, success_ratio=success_ratio, threshold=threshold)


def convert_boolean(series):
    """
    Convert common boolean representations to True/False.
    Unrecognized values become NaN.
    """
    truthy = {"true", "yes", "y", "1", "t", "on"}
    falsy = {"false", "no", "n", "0", "f", "off"}

    def normalize(value):
        if pd.isna(value):
            return pd.NA

        val = str(value).strip().lower()
        if val in truthy:
            return True
        if val in falsy:
            return False
        return pd.NA
    
    return series.apply(normalize)


def detect_email_column(series, col, threshold, stats):
    """Detect whether a column can be interpreted as email addresses."""
    if not check_missing(series):
        0, None

    parsed = convert_email(series)
    success_ratio = parsed.notna().mean()
    originally_missing = series.isna() | (series.astype(str).str.strip() == "")
    unconverted_values = (parsed.isna() & ~originally_missing).sum()
    confidence = round(success_ratio * 100, 2)

    return build_data_type_result(col, "email", stats["total_rows"], confidence, unconverted_values=unconverted_values, success_ratio=success_ratio, threshold=threshold)


def convert_email(series):
    """
    Normalize and convert a column to standard email format.
    """

    EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

    cleaned = (
        series.astype(str)
        .str.strip()
        .str.lower()
    )

    parsed = cleaned.where(cleaned.str.match(EMAIL_REGEX, na=False))

    return parsed


def detect_phone_number_column(series, col, threshold, stats):
    """Detect whether a column can be interpreted as a mobile number."""
    if not check_missing(series):
        0, None

    parsed = convert_phone_number(series)
    stringified = series.astype(str)

    success_ratio = parsed.notna().mean()
    originally_missing = series.isna() | (series.astype(str).str.strip() == "")
    unconverted_values = (parsed.isna() & ~originally_missing).sum()

    digit_ratio = stringified.str.replace(r"\D", "", regex=True).str.len().mean()
    total_len = stringified.str.len().replace(0, 1).mean()
    numeric_score = min(digit_ratio / total_len, 1)

    digit_lengths = stringified.str.replace(r"\D", "", regex=True).str.len()
    valid_length_ratio = digit_lengths.between(7, 15).mean()

    format_ratio = signal_regex_contain(series, r"[+\-\(\) ]")

    signals = [
        (0.3, success_ratio),
        (0.25, valid_length_ratio),
        (0.2, numeric_score),
        (0.15, format_ratio),
        (0.1, stats["uniqueness_ratio"])
    ]

    score = calc_score(signals)

    if stats["letter_ratio"] is not None:
        return score, None
    
    confidence = round(score * 100, 2)

    return score, build_data_type_result(col, "phone number", stats["total_rows"], confidence, unconverted_values=unconverted_values, success_ratio=success_ratio, threshold=threshold)


def convert_phone_number(series):
    """
    Normalize and convert a column to standard mobile phone number format.
    """
    PHONE_REGEX = re.compile(r"^\+?\d{7,15}$")

    cleaned = (
        series.astype(str)
        .str.strip()
        .str.replace(r"[^\d+]", "", regex=True)
    )

    parsed = cleaned.where(
        cleaned.str.match(PHONE_REGEX, na=False)
    )

    return parsed


def detect_url_column(series, col, threshold, stats):
    """Detect whether a column can be interpreted as a URL."""
    if not check_missing(series):
        0, None

    parsed = convert_url(series)
    success_ratio = parsed.notna().mean()
    originally_missing = series.isna() | (series.astype(str).str.strip() == "")
    unconverted_values = (parsed.isna() & ~originally_missing).sum()
    confidence = round(success_ratio * 100, 2)

    return build_data_type_result(col, "URL", stats["total_rows"], confidence, unconverted_values=unconverted_values, success_ratio=success_ratio, threshold=threshold)


def convert_url(series):
    cleaned = series.astype(str).str.strip()

    cleaned = cleaned.where(
        cleaned.str.startswith(("http://", "https://"), na=False),
        "https://" + cleaned
    )

    parsed = cleaned.where(
        cleaned.str.match(
            r"^https?://(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?:[:]\d+)?(?:[/?#].*)?$",
            na=False
        )
    )

    return parsed


def detect_country_code_column(series, col, threshold, stats):
    """Detect whether a column can be interpreted as country codes."""
    if not check_missing(series):
        0, None

    parsed = convert_country_code(series)
    success_ratio = parsed.notna().mean()
    originally_missing = series.isna() | (series.astype(str).str.strip() == "")
    unconverted_values = (parsed.isna() & ~originally_missing).sum()
    confidence = round(success_ratio * 100, 2)

    return build_data_type_result(col, "country code", stats["total_rows"], confidence, unconverted_values=unconverted_values, success_ratio=success_ratio, threshold=threshold)


def convert_country_code(series):
    """
    Normalize and convert a column to standard country code format (ISO).
    """
    cleaned = (
        series.astype(str)
        .str.strip()
        .str.upper()
    )

    COUNTRY_CODES = load_country_codes()

    return cleaned.where(cleaned.isin(COUNTRY_CODES))


def detect_postal_code_column(series, col, threshold, stats):
    """Detect whether a column can be interpreted as postal codes."""
    if not check_missing(series):
        0, None

    parsed = convert_postal_code(series)
    stringified = series.astype(str).str.strip().str.upper()

    success_ratio = parsed.notna().mean()
    originally_missing = series.isna() | (series.astype(str).str.strip() == "")
    unconverted_values = (parsed.isna() & ~originally_missing).sum()
    
    if stats["uniqueness_ratio"] < 0.01:
        uniqueness_score = 0
    elif stats["uniqueness_ratio"] > 0.9:
        uniqueness_score = 0.3
    else:
        uniqueness_score = 1

    lengths = stringified.str.len()
    length_score = lengths.between(4, 10).mean()

    signals = [
        (0.25, success_ratio),
        (0.25, uniqueness_score),
        (0.2, length_score),
        (0.15, stats["digit_ratio"]),
        (0.15, signal_regex_contain(series, r"[- ]"))
    ]

    score = calc_score(signals)

    if signal_regex_contain(parsed, r"[-/.]") is not None:
        return score, None
    confidence = round(score * 100, 2)

    return score, build_data_type_result(col, "postal code", stats["total_rows"], confidence, unconverted_values=unconverted_values, success_ratio=success_ratio, threshold=threshold)


def convert_postal_code(series):
    """
    Normalize and convert a column to standard postal code format.
    """
    cleaned = (
        series.astype(str)
        .str.strip()
        .str.upper()
    )

    valid = (
        cleaned.str.contains(r"\d", na=False) &
        cleaned.str.match(r"^(?=.*\d)[A-Z0-9\- ]{4,10}$", na=False)
    )

    cleaned = cleaned.where(valid)

    return cleaned


def detect_time_column(series, col, threshold, stats):
    """Detect whether a column can be interpreted as time."""
    if not check_missing(series):
        0, None

    parsed = convert_time(series)
    success_ratio = parsed.notna().mean()
    originally_missing = series.isna() | (series.astype(str).str.strip() == "")
    unconverted_values = (parsed.isna() & ~originally_missing).sum()

    no_letters = (~series.astype(str).str.contains(r"[A-Za-z]")).mean()
    colon_ratio = series.astype(str).str.contains(":").mean()
    length_mean = stats["length_mean"]
    length_score = 1 - min(abs(length_mean - 6) / 6, 1)

    signals = [
        (0.5, success_ratio),
        (0.15, colon_ratio),
        (0.2, no_letters),
        (0.15, length_score)
    ]

    score = calc_score(signals)
    confidence = round(score * 100, 2)

    return score, build_data_type_result(col, "time", stats["total_rows"], confidence, unconverted_values=unconverted_values, success_ratio=success_ratio, threshold=threshold)


def convert_time(series):
    """
    Normalize and convert a column to a standard time format.
    """
    cleaned = (series.astype(str).str.strip())
    parsed = pd.to_datetime(cleaned, errors="coerce", format="mixed")

    return parsed.dt.time


def detect_text_column(series, col, threshold, stats):
    if not check_missing(series):
        0, None

    cleaned = convert_text(series)
    originally_missing = series.isna() | (series.astype(str).str.strip() == "")
    unconverted_values = (cleaned.isna() & ~originally_missing).sum()
    success_ratio = cleaned.notna().mean()

    if stats["length_mean"] >= 30:
        length_score = 1
    elif stats["length_mean"] >= 15:
        length_score = 0.8
    elif stats["length_mean"] >= 5:
        length_score = 0.6
    else:
        length_score = 0.5

    signals = [
        (0.25, stats["letter_ratio"]),
        (0.2, stats["uniqueness_ratio"]),
        (0.2, length_score),
        (0.1, stats["digit_ratio"]),
        (0.1, signal_regex_contain(series, r"[.,;:!?]")),
        (0.15, stats["whitespace_ratio"])
    ]

    score = calc_score(signals)
    confidence = round(score * 100, 2)

    return score, build_data_type_result(col, "text", stats["total_rows"], confidence, unconverted_values=unconverted_values, success_ratio=success_ratio, threshold=threshold)


def convert_text(series):
    return (
        series.astype(str)
        .str.strip()
    )


def build_data_type_result(col,
                detected_type,
                total_rows,
                confidence,
                *,
                unconverted_values=None,
                success_ratio=None, 
                threshold=None,
                uniqueness_ratio=None,
                ):
    
    report = {
        "total_rows": total_rows,
        "column": col,
        "detected_type": detected_type,
        "confidence": confidence
    }

    if success_ratio is not None and threshold is not None:
        report["is_match"] = success_ratio >= threshold
    elif uniqueness_ratio is not None and threshold is not None:
            report["is_match"] = uniqueness_ratio >= threshold

    if unconverted_values is not None and unconverted_values != 0:
        report["warnings"] = (
            [f"{unconverted_values} values could not be converted"]
        )

    return report


def detect_column_type(series, col, detectors, threshold_for, stats):
    results = [ r for detector in detectors if (r := detector(series, col, threshold_for(detector), stats)) is not None ]

    matches = [r for r in results if r["is_match"]]

    return matches[0] if matches else None


def get_converter(detected_type):

    CONVERTERS = {
    "date": convert_date,
    "numeric": convert_numeric,
    "identifier": convert_id,
    "boolean": convert_boolean,
    "email": convert_email,
    "phone number": convert_phone_number,
    "URL": convert_url,
    "country code": convert_country_code,
    "postal code": convert_postal_code,
    "time": convert_time,
    "text": convert_text,
    "sparse": pd.to_numeric
    }

    return CONVERTERS.get(detected_type)


def detect_score_based_column_type(series, col, detectors, threshold_for, stats):
    best_score = 0
    best_result = None

    for detector in detectors:
        score, result = detector(series, col, threshold_for(detector), stats)
        #print(f"{col}: {detector} {score}")

        if score > best_score and result is not None:
            best_score = score
            best_result = result

    return best_result


def audit_conversion(series, converter_fn, col_name=None):
    """
    Apply a converter function and report only changed values.
    """

    converted = converter_fn(series)
    max_samples = 1

    original = series.copy()

    equal_mask = (original == converted) | (original.isna() & converted.isna())
    changed_mask = ~equal_mask

    changes = []

    for idx in series.index[changed_mask][:max_samples]:
        changes.append({
            "index": idx,
            "original": original.loc[idx],
            "converted": converted.loc[idx],
        })

    report = {
        "column": col_name if col_name else series.name,
        "total_changed": int(changed_mask.sum()),
        "percentage_changed": (changed_mask.sum() / len(series)) * 100,
        "changes": changes
    }

    return report, converted


def correct_data_types(df): 

    detected_types = {}

    detectors = ( 
        detect_sparse_column,
        detect_constant_column,
        detect_email_column, 
        detect_url_column, 
        detect_country_code_column,
    )

    score_based_detectors = (
        detect_id_column,

        detect_date_column, 
        detect_time_column, 

        detect_phone_number_column, 
        detect_text_column, 
        detect_postal_code_column, 

        detect_boolean_column,
        detect_numeric_column 
    )

    THRESHOLDS = {
        "email": 0.70, 
        "phone number": 0.80, 
        "url": 0.70, 
        "time": 0.90, 
        "country code": 0.95, 
        "id": 0.90, 
        "boolean": 0.80, 
        "sparse": 0.85
        }
    
    def detector_key(detector): 
        return ( 
            detector.__name__ 
            .replace("detect_", "") 
            .replace("_column", "") 
            .replace("_", " ") ) 
         
    DEFAULT_THRESHOLD = 0.7 
    
    def threshold_for(detector): 
        key = detector_key(detector) 
        return THRESHOLDS.get(key, DEFAULT_THRESHOLD)


    for col, series in df.items():
        if series.dropna().empty:
            continue

        stats = analyse_column(series)
        
        result = (
            detected
            if (detected := detect_column_type(series, col, detectors, threshold_for, stats))
            else detect_score_based_column_type(series, col, score_based_detectors, threshold_for, stats)
        )

        if not result:
            result["detected_type"] = None
            continue

        detected_types[col] = {
            "detected_type": result["detected_type"],
            "confidence":    result.get("confidence"),
            "unconverted_values":    result.get("unconverted_values"),
        }

    return detected_types
        

def compare_all_data_types(df, sheet, csv_sheet):

    logger.info("Data type comparison started")

    try:
        detected_types = correct_data_types(df)
        logger.info("Data type detection completed")

    except Exception as e:
        logger.exception(f"Data type detection failed: {e}")
        raise

    if sheet is not None:
        try:
            excel_types = extract_excel_types(sheet)
            logger.info("Data type extraction completed")

        except Exception as e:
            logger.exception(f"Data type extraction failed: {e}")
            raise

    if csv_sheet is not None:
        try:
            excel_types = extract_csv_types(df)
            logger.info("Data type extraction completed")

        except Exception as e:
            logger.exception(f"Data type extraction failed: {e}")
            raise

    logger.info("Data type comparison complete")

    return compare_types(excel_types, detected_types)


def correct_all_data_types(df, sheet, csv_sheet, apply=False, issue_logger=None, change_logger=None):

    report = compare_all_data_types(df, sheet, csv_sheet)

    sparse_constant_report = {}
    resolution_report = {}
    normalised_report = {}
    mixed_type_report = {}

    def _build_result(info, detected_type):
        return {
            "excel_type": info["excel_type"],
            "detected_type": detected_type,
            "confidence": info["confidence"],
            "unconverted_values": info.get("unconverted_values"),
            "affected": [col],
            "status": "requires review"
        }

    def _get_changed_indices(original, converted):
        changed_mask = ~(original.eq(converted) | (original.isna() & converted.isna()))
        return original.index[changed_mask]

    def _get_issue_metadata(detected_type, status, result):

        if status == "conflict":

            if detected_type in {"constant", "near_constant", "sparse"}:
                return "data_structure", "structure_detection"

            if result["unconverted_values"] is not None:
                return "mixed_type", "mixed_type_detection"

            return "data_type", "data_type_conversion"

        return "data_format", "format_normalisation"

    def _log_events(original, converted, changed_indices, col, issue_type, rule):

        logger = change_logger if apply else issue_logger

        if not logger:
            return

        for idx in changed_indices:

            if apply:

                logger.record(
                    entity_type="cell",
                    row=idx,
                    column=col,
                    old=original.at[idx],
                    new=converted.at[idx],
                    issue_type=issue_type,
                    rule=rule
                )

            else:

                logger.record(
                    entity_type="cell",
                    row=idx,
                    column=col,
                    value=original.at[idx],
                    issue_type=issue_type,
                    rule=rule
                )

    def _process_conversion(col, detected_type, status, result):

        converter_fn = get_converter(detected_type)

        if not converter_fn:
            result["action_taken"] = "skipped"
            return result

        audit_report, converted = audit_conversion(df[col], converter_fn, col)

        if audit_report["total_changed"] > 0:

            result["conversion_audit"] = audit_report
            result["affected_cells"] = audit_report["total_changed"]

            if audit_report["changes"]:
                sample = audit_report["changes"][0]
                result["sample_before"] = sample["original"]
                result["sample_after"] = sample["converted"]
            else:
                result["sample_before"] = None
                result["sample_after"] = None

            issue_type, rule = _get_issue_metadata(detected_type, status, result)

            original = df[col]
            changed_indices = _get_changed_indices(original, converted)

            _log_events(original, converted, changed_indices, col, issue_type, rule)

            if apply:
                df[col] = converted
                result["action_taken"] = "converted" if status == "conflict" else "normalised"
                result["status"] = "auto-resolved"
            else:
                result["action_taken"] = "proposed"

        else:
            return None

        return result

    def _route_result(col, detected_type, status, result):

        if not result:
            return

        if status == "conflict":

            if detected_type in {"constant", "near_constant", "sparse"}:
                sparse_constant_report[col] = result

            elif result["unconverted_values"] is not None:
                mixed_type_report[col] = result

            else:
                resolution_report[col] = result

        else:
            normalised_report[col] = result

    def _add_dataset_percentages():

        total_columns = len(df.columns)

        report_groups = [
            sparse_constant_report,
            resolution_report,
            normalised_report,
            mixed_type_report
        ]

        for report_dict in report_groups:

            affected_ratio = round(len(report_dict) / total_columns, 2) if total_columns > 0 else 0

            for result in report_dict.values():
                result["percentage_of_dataset"] = affected_ratio

    for col, info in report.items():

        detected_type = info["detected_type"]
        status = info["status"]

        result = _build_result(info, detected_type)
        result = _process_conversion(col, detected_type, status, result)

        _route_result(col, detected_type, status, result)

    _add_dataset_percentages()

    return df, resolution_report, normalised_report, sparse_constant_report, mixed_type_report
