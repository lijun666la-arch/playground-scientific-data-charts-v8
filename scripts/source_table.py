"""Read CSV, TSV or cached XLSX values with source row and column coordinates."""
import csv
import hashlib
from contextlib import closing


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file, delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
        while True:
            line = reader.line_num + 1
            values = next(reader, None)
            if values is None:
                return
            if values:
                yield line, values


def workbook_rows(path, sheet):
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet not in book.sheetnames:
            raise ValueError(f"{path.name}: choose a worksheet from {book.sheetnames}")
        for line, row in enumerate(book[sheet].values, 1):
            if any(value is not None for value in row):
                yield line, [str(value) if value is not None else "" for value in row]
    finally:
        book.close()


def column_name(number):
    name = ""
    while number:
        number, position = divmod(number - 1, 26)
        name = chr(65 + position) + name
    return name


def table(series, root):
    path = (root / series["file"]).resolve()
    suffix = path.suffix.lower()
    workbook = suffix in (".xlsx", ".xlsm")
    if workbook:
        sheet = series.get("sheet")
        stream = workbook_rows(path, sheet)
    elif suffix in (".csv", ".tsv"):
        stream = csv_rows(path)
    else:
        raise ValueError(f"unsupported source table format: {path.suffix}")
    error = series.get("error", [])
    error = [error] if isinstance(error, str) else error
    where = series.get("where", {})
    fields = [series["x"], series["y"], *error, *where]
    if series.get("value"):
        fields.append(series["value"])
    header_row = series.get("header_row", 1)
    if not isinstance(header_row, int) or header_row < 1:
        raise ValueError("header_row must be a positive integer")
    with closing(stream):
        headers = next((row for line, row in stream if line == header_row), [])
        if workbook:
            while headers and not headers[-1]:
                headers.pop()
        if not headers or len(set(headers)) != len(headers) or any(not key for key in headers):
            raise ValueError(f"{path.name}:{header_row}: missing, empty or duplicate headers")
        missing = sorted(set(fields) - set(headers))
        if missing:
            raise ValueError(f"{path.name}: missing columns {missing}")
        columns = {key: column_name(headers.index(key) + 1) for key in fields}
        records = []
        for line, values in stream:
            if workbook and len(values) > len(headers) and not any(values[len(headers):]):
                values = values[:len(headers)]
            if len(values) != len(headers):
                raise ValueError(f"{path.name}:{line}: incorrect number of fields")
            row = dict(zip(headers, values))
            if any(row[key] != str(value) for key, value in where.items()):
                continue
            if any(not row[key].strip() for key in fields):
                raise ValueError(f"{path.name}:{line}: empty plotted field or missing cached formula result")
            records.append({"line": line, "fields": {key: row[key] for key in columns},
                            "cells": {key: f"{col}{line}" for key, col in columns.items()}})
    if not records:
        raise ValueError(f"{path.name}: no rows after filtering")
    source = {"file": series["file"], "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
              "header_row": header_row, "columns": columns}
    if workbook:
        source.update(sheet=sheet, cell_mode="stored values; formulas require cached values")
    return records, error, source
