import pandas as pd
import logging
from validation import _build_from_mask
from graphs import save_plot


logger = logging.getLogger(__name__)


def validate_statistical_outliers(series, method="iqr", issue_logger=None):

    def _compute_mask(numeric, valid):
        threshold = 3
        match method:
            case "iqr":
                q1, q3 = valid.quantile(0.25), valid.quantile(0.75)
                iqr = q3 - q1
                return (numeric < (q1 - 2.5 * iqr)) | (numeric > (q3 + 2.5 * iqr))

            case "zscore":
                std = valid.std()
                if std == 0:
                    return None
                z_scores = (numeric - valid.mean()) / std
                return z_scores.abs() > threshold

            case _:
                raise logger.error(f"Invalid outlier method '{method}'. Expected 'iqr' or 'zscore'.")
    
    
    if method == 'iqr':
        METHOD = 'IQR'
    else:
        METHOD = 'Z-score'


    def _log_issues(indices):
        if not issue_logger:
            return
        for idx in indices:
            issue_logger.record(
                entity_type="cell",
                row=idx,
                column=series.name,
                value=series.at[idx],
                issue_type="statistical_outlier",
                rule=METHOD,
                
            )

    numeric = pd.to_numeric(series, errors="coerce")
    valid = numeric.dropna()

    if len(valid) == 0:
        return None

    invalid_mask = _compute_mask(numeric, valid)

    if invalid_mask is None:
        return None

    invalid_mask = invalid_mask.reindex(series.index, fill_value=False)
    indices = numeric[invalid_mask].index.tolist()
    meta = {"indices": indices}

    _log_issues(indices)

    return _build_from_mask(series.to_frame(), invalid_mask, involved_cols=[series.name], meta=meta)


def get_most_affected_column(report, impact_fn, *, minimize=False, threshold=None):

    scored = {
        col: impact_fn(result)
        for col, result in report.items()
        if isinstance(result, dict)
    }

    if not scored:
        return None, 1 if minimize else 0

    if minimize:
        best_col = min(scored, key=scored.get)
    else:
        best_col = max(scored, key=scored.get)

    best = scored[best_col]

    if threshold is not None:
        below_threshold = best > threshold if minimize else best < threshold

        if below_threshold:
            return None, 1 if minimize else 0

    return best_col, best


def plot_outliers(df, stats_report):
    plots = {}

    if stats_report:
        col, impact = get_most_affected_column(stats_report, impact_fn=lambda result: result.get("invalid_percentage", 0), threshold=1)

        if col:
            plots["statistical"] = save_plot(df[col], col, plot_type="box")

    return plots if plots else None


def detect_all_outliers(df, method="iqr", issue_logger=None):
    stats_report = {}

    logger.info("Outlier detection started")

    for col, series in df.items():
        try:
            result = validate_statistical_outliers(series, method=method, issue_logger=issue_logger)
            if result:
                stats_report[col] = result
        except Exception as e:
            logger.exception(f"Statistical outlier detection failed: {e}")
            raise

    try:
        plots = plot_outliers(df, stats_report)
    except Exception as e:
        logger.exception(f"Outlier graph plotting failed: {e}")
        raise
        

    def _add_dataset_percentages():

        total_rows = len(df)

        affected_rows = set()

        for result in stats_report.values():

            affected_rows.update(
                result.get("meta", {}).get("indices", [])
            )

        percentage = (
            round(len(affected_rows) / total_rows, 2)
            if total_rows > 0 else 0
        )

        for result in stats_report.values():
            result["percentage_of_dataset"] = percentage

    _add_dataset_percentages()

    logger.info("Outlier detection completed")

    return stats_report, plots


def _extract_mask(df, result):
    mask = pd.Series(False, index=df.index)

    if not result:
        return mask

    indices = result.get("meta", {}).get("indices", [])
    mask.loc[indices] = True
    return mask


def delete_outliers(df, result):
    mask = _extract_mask(df, result)
    return df.loc[~mask].copy()


def cap_outliers(df, column, result, method="iqr"):
    mask = _extract_mask(df, result)

    if not mask.any():
        return  ()

    cleaned =  ()
    numeric = pd.to_numeric(cleaned[column], errors="coerce")
    valid = numeric[~mask].dropna()

    if valid.empty:
        return cleaned

    match method:
        case "iqr":
            q1, q3 = valid.quantile(0.25), valid.quantile(0.75)
            iqr = q3 - q1
            lower = q1 - 1.5 * iqr
            upper = q3 + 1.5 * iqr

        case _:
            raise ValueError(method)

    cleaned.loc[mask, column] = numeric.clip(lower, upper)[mask]

    return cleaned


def impute_outliers(df, column, result, strategy="median"):
    mask = _extract_mask(df, result)

    if not mask.any():
        return df

    cleaned = df.copy()
    valid = cleaned.loc[~mask, column].dropna()

    if valid.empty:
        return cleaned

    match strategy:
        case "median":
            fill = pd.to_numeric(valid, errors="coerce").median()

        case "mean":
            fill = pd.to_numeric(valid, errors="coerce").mean()

        case "mode":
            fill = valid.mode().iloc[0]

        case _:
            raise ValueError(strategy)

    cleaned.loc[mask, column] = fill
    return cleaned


def fix_stat_outliers(df, stats_report, args, change_logger=None):

    def _collect_rows(indices, column):
        return [{"row": idx, "old": df.at[idx, column]} for idx in indices]


    def _apply_action(column, result, rows):
        match args.outlier_action:
            case "delete":
                df_out = delete_outliers(df, result)
                for row in rows:
                    row["new"] = None
                return df_out

            case "cap":
                df_out = cap_outliers(df, column, result)
                for row in rows:
                    row["new"] = df_out.at[row["row"], column]
                return df_out

            case "impute":
                df_out = impute_outliers(df, column, result, strategy=args.outlier_impute)
                for row in rows:
                    row["new"] = df_out.at[row["row"], column]
                return df_out

            case _:
                raise ValueError(f"Unknown outlier_action: '{args.outlier_action}'")


    def _log_changes(rows, column):
        if not change_logger:
            return
        for row in rows:
            change_logger.record(
                entity_type="cell",
                row=row["row"],
                column=column,
                old=row["old"],
                new=row["new"],
                issue_type="statistical_outlier",
                rule=args.outlier_action
            )


    def _build_col_report(rows, column, indices):
        return {
            "action": args.outlier_action,
            "invalid_percentage": round(len(indices) / len(df) * 100, 2),
            "changes": rows,
            "affected": [column],
            "status": "auto-resolved"
        }

    report = {}

    if not args.fix_outliers or not stats_report:
        return df, report

    for result in stats_report.values():
        column = result["columns"][0]
        indices = result["meta"]["indices"]
        rows = _collect_rows(indices, column)

        df = _apply_action(column, result, rows)
        _log_changes(rows, column)
        report[column] = _build_col_report(rows, column, indices)

    return df, report


def plot_corrections(df, fix_report=None):
    plots = {}

    if fix_report:
        col, _ = get_most_affected_column(fix_report, impact_fn=lambda result: result.get("invalid_percentage", 0), threshold=1)

        if col:
            plots["statistical"] = save_plot(df[col], col, plot_type="box")

    return plots if plots else None


def fix_outliers(df, stats_report, args, change_logger=None):
    logger.info("Outlier correction started")

    try:
        df, stat_fix_report = fix_stat_outliers(df, stats_report, args, change_logger=change_logger)
    except Exception as e:
        logger.exception(f"Statistical outlier correction failed: {e}")
        raise

    try:
        plots = plot_corrections(df, stat_fix_report)
    except Exception as e:
        logger.exception(f"Outlier graph plotting failed: {e}")
        raise

    logger.info("Outlier detection completed")

    return df, stat_fix_report, plots