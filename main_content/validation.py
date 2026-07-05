import logging, re
import pandas as pd


logger = logging.getLogger(__name__)


CROSS_COLUMN_RULES = [
    ("less_than",        "start_date",  "end_date",  "Start date must be before end date"),
    ("less_than",        "birth_date",  "end_date",  "Birth date must be before end date"),
    ("less_than",        "discount",    "price",     "Discount must be less than price"),
    ("computed_total",   "quantity",    "price",     "total", "Quantity × price should equal total"),
    ("age_vs_birthdate", None,          None,        "Age must be consistent with birth date"),
    ("percentage_range", None,          None,        "Percentage values must be within valid range"),
    ("functional_dep",   None,          None,        "Foreign key should map to a single value"),
]

SEMANTIC_VALIDATORS = {
    "age": {
        "validator": lambda s: validate_numeric_range(s, min=0, max=120),
        "rule": "Age must be between 0 and 120"
    },
    "price": {
        "validator": lambda s: validate_numeric_range(s, min=0),
        "rule": "Price cannot be negative"
    },
    "discount": {
        "validator": lambda s: validate_numeric_range(s, min=0, max=100),
        "rule": "Discount must be between 0 and 100"
    },
    "birth_date": {
        "validator": lambda s: validate_date_range(s, min="1900-01-01", max=pd.Timestamp.today()),
        "rule": "Birth date must be between 1900 and today"
    },
    "phone_number": {
        "validator": lambda s: validate_length(s, min=7, max=15),
        "rule": "Phone number length must be between 7 and 15 digits"
    },
    "postal_code": {
        "validator": lambda s: validate_length(s, min=4, max=9),
        "rule": "Postal code length must be between 4 and 9 characters"
    },
    "past_only": {
        "validator": lambda s: validate_date_range(s, max=pd.Timestamp.today()),
        "rule": "Past date must be before today"
    },
    "percentage": {
        "validator": lambda s: validate_numeric_range(s, min=0, max=100),
        "rule": "Percentage must be between 0 and 100"
    },
    "quantity": {
        "validator": lambda s: validate_numeric_range(s, min=0),
        "rule": "Quantity cannot be negative"
    }
}


def validate_all_columns(df, issue_logger=None):
    results = {}

    roles = infer_semantic_roles(df)

    logger.info("Validation started")

    try:
        results["single_column"] = validate_single_columns(df, roles, issue_logger=issue_logger)
    except Exception as e:
        logger.exception(f"Single column validation failed: {e}")
        raise

    try:
        results["across_column"] = validate_across_columns(df, roles, issue_logger=issue_logger)
    except Exception as e:
        logger.exception(f"Across column validation failed: {e}")
        raise

    logger.info("Validation completed")

    def _add_dataset_percentages():

        total_columns = len(df.columns)

        for report_key in ["single_column", "across_column"]:

            report = results.get(report_key, {})
            affected_columns = set()

            for item in report.values():
                affected_columns.update(item.get("affected", []))

            percentage = (round(len(affected_columns) / total_columns, 2) if total_columns > 0 else 0)

            for item in report.values():
                item["percentage_of_dataset"] = percentage

    _add_dataset_percentages()

    return results
    

def infer_semantic_roles(df):

    roles = {}

    SEMANTIC_KEYWORDS = {
    "age": ["age", "years_old", "yrs"],
    "price": ["price", "amount", "cost", "total", "fee", "value", "sum", "balance"],
    "discount": ["discount", "rebate", "promo"],
    "start_date": ["start", "begin", "from"],
    "end_date": ["end", "finish", "to", "expiry"],
    "birth_date": ["birth", "dob", "born"],
    "phone_number": ["phone number", "mobile", "tel"],
    "postal_code": ["zip", "postal", "postcode"],
    "past_only": [
        "hire", "hired", "start",
        "purchase", "bought", "transaction",
        "enrollment", "enrolled",
        "registration", "registered",
        "death", "died",
        "invoice", "created", "completed"
    ],
    "percentage": ["percent", "pct", "rate"],
    "quantity": ["qty", "quantity", "units", "items"],
    "measurement": ["measurement", "measure", "size", "dimension", "length", "width", "height", "weight", "volume", "distance"],
    "total":      ["total", "grand_total", "net", "subtotal", "revenue", "earnings", "sales"],
    "id":         ["id", "key", "uid", "uuid", "ref", "code"], 
    "foreign_id": [],   # populated dynamically 
    "status":     ["status", "state", "stage", "flag"],
    "country":    ["country", "nation", "territory"],
    "city":       ["city", "town", "municipality", "locality"],
    "gender":     ["gender", "sex"],
    "title":      ["title", "salutation", "prefix"],
    "name":       ["name", "fullname", "full_name", "firstname", "lastname", "surname"],
    "email":      ["email", "e_mail", "mail"]
    }
    
    for col in df.keys():
        name = col.lower()

        for role, keywords in SEMANTIC_KEYWORDS.items():
            if role == "foreign_id":
                continue
            if any(re.search(rf'\b{re.escape(k)}\b', name) for k in keywords):
                roles.setdefault(role, []).append(col)

    id_cols = set(roles.get("id", []))
    fk_candidates = [
        col for col in df.keys()
        if re.search(r'(_id|_code|_ref|_key)$', col.lower())
        and col not in id_cols
    ]
    if fk_candidates:
        roles["foreign_id"] = fk_candidates

    return roles


def validate_single_columns(df, roles, issue_logger=None, logger=None):

    if not roles:
        return {}

    def _validate_column(col, config):

        if col not in df.columns:
            if logger:
                logger.warning(f"Validation skipped: column '{col}' not found")
            return None

        if not isinstance(config, dict):
            if logger:
                logger.error(f"Invalid validator config for column '{col}'")
            return None

        validator = config.get("validator")
        rule = config.get("rule", "unknown_rule")

        if not callable(validator):
            if logger:
                logger.error(f"Validator for column '{col}' is missing or not callable")

            return None

        try:
            result = validator(df[col])

        except Exception as e:
            if logger:
                logger.exception(f"Validator crashed for column '{col}': {e}")
            return {
                "rule": rule,
                "affected": [col],
                "status": "validation_error",
                "error": str(e),
                "invalid_count": 0,
                "invalid_indices": []
            }

        if result is None:
            if logger:
                logger.warning(f"Validator returned None for column '{col}'")
            return None

        if not isinstance(result, dict):
            if logger:
                logger.error(f"Validator for column '{col}' returned "f"{type(result).__name__} instead of dict")
            return None

        invalid_count = result.get("invalid_count")

        if invalid_count is None:
            if logger:
                logger.error(f"Validator result for column '{col}' "f"is missing 'invalid_count'")
            return None

        if invalid_count == 0:
            return None

        result.setdefault("invalid_indices", [])

        return {
            **result,
            "rule": rule,
            "affected": [col],
            "status": "requires review"
        }

    def _log_column_issues(col, result, rule):

        if not issue_logger:
            return

        invalid_indices = result.get("invalid_indices", [])

        if not isinstance(invalid_indices, list):
            if logger:
                logger.warning(
                    f"'invalid_indices' for column '{col}' is not a list"
                )
            return

        for idx in invalid_indices:

            if idx not in df.index:
                if logger:
                    logger.warning(
                        f"Invalid index '{idx}' for column '{col}'"
                    )
                continue

            try:
                value = df.at[idx, col]
            except Exception:
                value = None

            issue_logger.record(
                entity_type="cell",
                row=idx,
                column=col,
                value=value,
                issue_type="logic_validation",
                rule=rule,
                
            )

    results = {}

    for role, cols in roles.items():

        if not isinstance(cols, (list, tuple, set)):
            if logger:
                logger.warning(
                    f"Role '{role}' columns are not iterable"
                )
            continue

        config = SEMANTIC_VALIDATORS.get(role)

        if not config:
            if logger:
                logger.info(
                    f"No semantic validator configured for role '{role}'"
                )
            continue

        for col in cols:

            try:
                result = _validate_column(col, config)

                if result:
                    _log_column_issues(col, result, config.get("rule"))
                    results[col] = result

            except Exception as e:
                if logger:
                    logger.exception(
                        f"Unexpected validation failure for column '{col}': {e}"
                    )

                results[col] = {
                    "rule": config.get("rule", "unknown_rule"),
                    "affected": [col],
                    "status": "validation_error",
                    "error": str(e)
                }

    return results


def validate_across_columns(df, roles, issue_logger=None):

    def _build_key(rule, check_type):
        if len(rule) >= 3 and rule[1]:
            return f"{check_type}_{rule[1]}_{rule[2]}"
        return check_type


    def _log_cross_column_issues(result, check_type):
        if not issue_logger or not isinstance(result, dict):
            return

        indices = result.get("invalid_indices", [])
        columns = result.get("columns", [])
        rule_str = result.get("rule", check_type)

        for idx in indices:
            issue_logger.record(
                entity_type="row",
                row=idx,
                column=columns[0] if len(columns) == 1 else None,
                value=result.get("meta", {}).get("offending_value"),
                issue_type="logic_validation_across_columns",
                rule=rule_str,
                
            )

    results = {}

    for rule in CROSS_COLUMN_RULES:
        check_type = rule[0]
        result = run_cross_column_check(df, roles, rule)

        if not result:
            continue

        if check_type == "functional_dep" and isinstance(result, dict):
            for key, sub_result in result.items():
                _log_cross_column_issues(sub_result, check_type)
            results.update(result)

        else:
            key = _build_key(rule, check_type)
            _log_cross_column_issues(result, check_type)
            results[key] = result

    return results


def validate_range(series, parsed, min_val=None, max_val=None):
    parsed = pd.to_numeric(parsed, errors="coerce")

    invalid_mask = pd.Series(False, index=series.index)
    invalid_mask |= parsed.isna() & series.notna()

    if min_val is not None:
        invalid_mask |= parsed < min_val

    if max_val is not None:
        invalid_mask |= parsed > max_val

    invalid_indices = series.index[invalid_mask].tolist()
    invalid_count = len(invalid_indices)

    if invalid_count == 0:
        return None, None, None, None

    invalid_percentage = round(invalid_count / len(series) * 100, 2)
    sample_rows = series.loc[invalid_indices].tolist()[:5]

    return invalid_count, invalid_percentage, sample_rows, invalid_indices


def validate_numeric_range(series, min=None, max=None):
    numeric = pd.to_numeric(series, errors="coerce")
    invalid_count, invalid_percentage, sample_rows, invalid_indices = validate_range(series, numeric, min, max)

    if invalid_count is None:
        return None

    return build_validation_result(
        invalid_count, invalid_percentage, sample_rows,
        columns=[series.name], invalid_indices=invalid_indices
    )


def validate_date_range(series, min=None, max=None):
    parsed = pd.to_datetime(series, errors="coerce")
    invalid_count, invalid_percentage, sample_rows, invalid_indices = validate_range(series, parsed, min, max)

    if invalid_count is None:
        return None

    return build_validation_result(
        invalid_count, invalid_percentage, sample_rows,
        columns=[series.name], invalid_indices=invalid_indices
    )


def validate_length(series, min=None, max=None):
    cleaned = (
        series.astype(str)
        .str.strip()
        .str.replace(r"[^\d+]", "", regex=True)
    )
    length = cleaned.str.len()
    invalid_count, invalid_percentage, sample_rows, invalid_indices = validate_range(series, length, min, max)

    if invalid_count is None:
        return None

    return build_validation_result(
        invalid_count, invalid_percentage, sample_rows,
        columns=[series.name], invalid_indices=invalid_indices
    )


def check_less_than(df, roles, role1, role2):
    """role1 < role2 must hold (e.g. discount < price, start_date < end_date)."""
    if role1 not in roles or role2 not in roles:
        return None

    col_pairs = [(c1, c2) for c1 in roles[role1] for c2 in roles[role2]]
    invalid_mask = pd.Series(False, index=df.index)
    involved_cols = []

    for c1, c2 in col_pairs:
        both_present = df[c1].notna() & df[c2].notna()
        invalid_mask |= both_present & (df[c1] >= df[c2])
        involved_cols.extend([c1, c2])

    return _build_from_mask(df, invalid_mask, involved_cols)


def check_computed_total(df, roles, factor1_role, factor2_role, total_role, tolerance=0.01):
    """factor1 * factor2 ≈ total (e.g. quantity * price ≈ total)."""
    if not all(r in roles for r in [factor1_role, factor2_role, total_role]):
        return None

    invalid_mask = pd.Series(False, index=df.index)
    involved_cols = []

    for c1 in roles[factor1_role]:
        for c2 in roles[factor2_role]:
            for ct in roles[total_role]:
                all_present = df[c1].notna() & df[c2].notna() & df[ct].notna()
                computed    = df[c1] * df[c2]
                tol_margin  = computed.abs() * tolerance
                mismatch    = (df[ct] - computed).abs() > tol_margin
                invalid_mask |= all_present & mismatch
                involved_cols.extend([c1, c2, ct])

    return _build_from_mask(df, invalid_mask, involved_cols)


def check_age_vs_birthdate(df, roles):
    """Computed age from birth_date should match age column within ±1 year."""
    if "age" not in roles or "birth_date" not in roles:
        return None

    invalid_mask = pd.Series(False, index=df.index)
    involved_cols = []
    today = pd.Timestamp.today()

    for a_col in roles["age"]:
        for b_col in roles["birth_date"]:
            both_present = df[a_col].notna() & df[b_col].notna()
            computed_age = ((today - pd.to_datetime(df[b_col], errors="coerce")).dt.days / 365.25)
            mismatch     = (computed_age - df[a_col]).abs() > 1
            invalid_mask |= both_present & mismatch
            involved_cols.extend([a_col, b_col])

    return _build_from_mask(df, invalid_mask, involved_cols)


def check_percentage_range(df, roles):
    """Percentage columns should fall within 0–1 or 0–100 (auto-detected)."""
    if "percentage" not in roles:
        return None

    invalid_mask = pd.Series(False, index=df.index)
    involved_cols = []

    for col in roles["percentage"]:
        if df[col].dtype not in ["float64", "int64"]:
            continue
        scale = 1 if df[col].max() <= 1.0 else 100
        out_of_range = df[col].notna() & ~df[col].between(0, scale)
        invalid_mask |= out_of_range
        involved_cols.append(col)

    return _build_from_mask(df, invalid_mask, involved_cols)


def check_functional_dependency(df, roles):

    if "foreign_id" not in roles:
        return None

    issues = {}

    for fk_col in roles["foreign_id"]:
        stem   = re.sub(r'(_id|_code|_ref|_key)$', '', fk_col.lower())
        paired = [
            c for c in df.columns
            if c != fk_col
            and stem in c.lower()
            and c not in roles.get("id", [])
        ]
        for p_col in paired:
            mapping      = df.groupby(fk_col)[p_col].nunique()
            inconsistent = mapping[mapping > 1].index.tolist()
            if inconsistent:
                issues[f"{fk_col} → {p_col}"] = {
                    "invalid_count":      len(inconsistent),
                    "invalid_percentage": round(len(inconsistent) / df[fk_col].nunique() * 100, 2),
                    "sample_rows":        inconsistent[:5],
                    "columns":            [fk_col, p_col],
                }

    return issues or None


def _build_from_mask(df, mask, involved_cols, meta=None):
    invalid_indices = df[mask].index.tolist()
    invalid_count   = len(invalid_indices)

    if invalid_count == 0:
        return None

    return build_validation_result(
    invalid_count=invalid_count,
    invalid_percentage=round(invalid_count / len(df) * 100, 2),
    invalid_indices=invalid_indices,
    sample_rows=df.loc[invalid_indices].head(5).to_dict(orient="records"),
    columns=list(dict.fromkeys(involved_cols)),
    meta=meta,
)


def run_cross_column_check(df, roles, rule):
    check_type  = rule[0]
    description = rule[-1]

    match check_type:
        case "less_than":
            _, role1, role2, _ = rule
            result = check_less_than(df, roles, role1, role2)

        case "computed_total":
            _, role1, role2, role3, _ = rule
            result = check_computed_total(df, roles, role1, role2, role3)

        case "age_vs_birthdate":
            result = check_age_vs_birthdate(df, roles)

        case "percentage_range":
            result = check_percentage_range(df, roles)

        case "functional_dep":
            result = check_functional_dependency(df, roles)

        case _:
            return None

    if check_type == "functional_dep":
        if result:
            for key, val in result.items():
                val["rule"] = f"{description}: {key}"
        return result

    if result:
        result["rule"] = description

    return result


def build_validation_result(invalid_count, invalid_percentage, sample_rows, columns=None, meta=None, invalid_indices=None):
    result = {
        "invalid_count": invalid_count,
        "invalid_percentage": invalid_percentage,
        "invalid_indices": invalid_indices or [],
        "sample_rows": sample_rows,
        "columns": columns or [],
        "affected": columns or [],
        "status": "requires review"
    }

    if meta:
        result["meta"] = meta 
    
    if invalid_percentage > 10:
        result["severity"] = "high"
    elif invalid_percentage > 5:
        result["severity"] = "medium"
    else:
        result["severity"] = "low"

    return result