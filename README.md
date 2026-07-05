# CSV & Excel Data Cleaner & Report Generator

A CLI tool that detects errors and anomalies in CSV/Excel files, then produces a report detailing issues and fixes. For Excel files, an issue list is auto-generated as a new worksheet. The tool can also clean the file directly — all changes are documented in both the report and the workbook.

## Features

- Detects non-standard, blank, or duplicate headers
- Finds duplicate rows (full or partial)
- Normalizes inconsistent casing and whitespace
- Corrects mis-typed data columns (e.g. numeric fields stored as text)
- Validates format of URLs, emails, and phone numbers
- Flags sparse and constant columns
- Detects mixed-type columns
- Quantifies and locates missing data
- Runs rule-based validity checks (e.g. negative ages, discount exceeding price)
- Detects statistical outliers (Z-score or IQR)
- Generates a polished PDF audit report
- Auto-generates an issue log worksheet within Excel files
- Cleans data directly, with all changes logged

## Installation

1. Clone the repo and install dependencies:
   ```
   pip install -r requirements.txt
   ```
2. Place the file you want to assess inside `main_content/original_data/`.
3. Run all CLI commands from within the `main_content` folder.

## Setup

This tool uses the DocRaptor API to generate PDF reports.

1. Copy `.env.example` to `.env` and add your DocRaptor API key.
2. Fill in `config.yaml` for personalized report summaries and client info (client name, dataset name, etc).

## Usage

Run from within `main_content`:

```
python script.py data.csv -cdt -n
```

### CLI Options

| Flag                           | Description                                   |
| ------------------------------ | --------------------------------------------- |
| `-cdt`, `--correct_data_types` | Apply data type correction                    |
| `-n`, `--normalize_headers`    | Normalize headers                             |
| `-dd`, `--dedupe`              | Remove duplicate rows                         |
| `-cn`, `--cell_norm`           | Normalize cell values                         |
| `-d`, `--drop_missing`         | Drop rows with high % of missing values       |
| `-f`, `--fill`                 | Fill missing values, e.g. `age=0 fare=0`      |
| `-fo`, `--fix_outliers`        | Fix outliers                                  |
| `-oa`, `--outlier_action`      | Outlier treatment: `delete`, `cap`, `impute`  |
| `-i`, `--outlier_impute`       | Imputation strategy: `mean`, `median`, `mode` |

## Sample Output

See `sample_report.pdf` in `main_content` for an example report.

## License

MIT
