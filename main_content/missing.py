import logging
import numpy as np


logger = logging.getLogger(__name__)

def analyze_all_missing_data(df, fill_dict, apply=False, issue_logger=None, change_logger=None):
    logger.info("Missing data analysis started")

    try:
        df, missing_report = analyze_missing_data(
            df,
            apply=apply,
            issue_logger=issue_logger,
            change_logger=change_logger
        )
        df, fill_report = fill_missing_values(
            df,
            fill_dict,
            apply=apply,
            issue_logger=issue_logger,
            change_logger=change_logger
        )
        logger.info("Missing data analysis completed")
        return df, missing_report, fill_report

    except Exception:
        logger.exception("Missing data analysis failed")
        raise


def analyze_missing_data(df, apply=False, drop_threshold=70, issue_logger=None, change_logger=None):


    def _compute_column_stats():
        missing_mask = df.isna()
        column_stats = {}
        columns_to_drop = []

        for col in df.columns:
            col_missing = int(missing_mask[col].sum())
            if not col_missing:
                continue

            col_total = len(df)
            col_percentage = round(col_missing / col_total * 100, 2) if col_total else 0.0
            should_drop = col_percentage >= drop_threshold

            column_stats[col] = {
                "missing_values": col_missing,
                "percentage_missing": col_percentage,
                "threshold": drop_threshold,
                "exceeds_threshold": should_drop,
                "action_taken": "dropped" if (apply and should_drop) else "flagged"
            }

            if apply and should_drop:
                columns_to_drop.append(col)

        return missing_mask, column_stats, columns_to_drop


    def _log_cell_issues(missing_mask):
        if not issue_logger:
            return

        rows, cols = np.where(missing_mask)

        for row_idx, col_idx in zip(rows, cols):
            issue_logger.record(
                entity_type="cell",
                row=df.index[row_idx],
                column=df.columns[col_idx],
                value=None,
                issue_type="missing_data",
                rule="missing_value"
            )

    def _log_column_drops(columns_to_drop, missing_mask):
        if not change_logger:
            return

        for col in columns_to_drop:
            rows = df.index[missing_mask[col]]

            for row in rows:
                change_logger.record(
                    entity_type="cell",
                    row=row,
                    column=col,
                    old=None,
                    new=None,
                    issue_type="missing_data",
                    rule="column_dropped_for_missingness"
                )


    def _build_report(missing_mask, column_stats, columns_to_drop):
        total_cells = df.size
        total_missing = int(missing_mask.sum().sum())
        total_percentage = round((total_missing / total_cells), 2) if total_cells else 0

        affected = list(column_stats.keys())

        report = {
            "dataset_summary": {
                "total_missing_values": total_missing,
                "percentage_missing": total_percentage * 100,
                "percentage_of_dataset" : total_percentage
            },
            "column_summary": {
                "column_analysis": column_stats,
                "affected": affected,
                "columns_dropped": columns_to_drop if apply else [],
                "action_taken": ("applied" if apply else "proposed"),
                "status": ("auto-resolved" if apply else "requires review")
            }
        }

        if (total_percentage * 100) > 10:
            report["severity"] = "high"
        elif (total_percentage * 100) > 5:
            report["severity"] = "medium"
        else:
            report["severity"] = "low"

        return report

    missing_mask, column_stats, columns_to_drop = _compute_column_stats()

    if apply:
        _log_column_drops(columns_to_drop)
        df = df.drop(columns=columns_to_drop)
    else:
        _log_cell_issues(missing_mask)

    report = _build_report(missing_mask, column_stats, columns_to_drop)

    return df, report


def fill_missing_values(df, fill_dict, apply=False, issue_logger=None, change_logger=None):
    if not fill_dict:
        return df, {}


    def _log_fill_issues(col, indices):
        if not issue_logger:
            return
        for idx in indices:
            issue_logger.record(
                entity_type="cell",
                row=idx,
                column=col,
                value=np.nan,
                issue_type="missing_data",
                rule="imputation",
                
            )


    def _log_fill_changes(col, indices, value):
        if not change_logger:
            return
        for idx in indices:
            change_logger.record(
                entity_type="cell",
                row=idx,
                column=col,
                old=np.nan,
                new=value,
                issue_type="missing_data",
                rule="imputation"
            )


    def _build_col_report(col, missing_mask, indices, value):
        max_samples = 5
        sample_indices = indices[:max_samples]
        samples = [
            {
                "index": idx,
                "old_value": np.nan,
                "new_value": value
            }
            for idx in sample_indices
        ]
        return {
            "filled_count": int(missing_mask.sum()),
            "percentage_filled": round(missing_mask.sum() / len(df) * 100, 2),
            "sample": samples
        }

    report = {}

    for col, value in fill_dict.items():
        if col not in df.columns:
            logger.warning(f"Column '{col}' not found in DataFrame. Skipping.")
            continue

        missing_mask = df[col].isna()

        if not missing_mask.any():
            continue

        indices = df.index[missing_mask].tolist()

        if apply:
            _log_fill_changes(col, indices, value)
            df[col] = df[col].fillna(value)
        else:
            _log_fill_issues(col, indices)

        report[col] = _build_col_report(col, missing_mask, indices, value)

    return df, report