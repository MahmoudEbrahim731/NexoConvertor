"""Lossless Tabular & Hierarchical Data converter (CSV, XLSX, JSON, XML, MD) with lazy imports."""

from __future__ import annotations

import csv
import gc
import html as html_lib
import json
import re
import shutil
import threading
import zipfile
from io import StringIO
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.core.converters.base import (
    BaseConverter,
    ConversionError,
    ProgressCallback,
    atomic_output_path,
    check_cancelled,
    validate_readable_file,
)
from app.core.models import ConversionOptions, FileFormat
from app.core.text_fidelity import (
    detect_direction,
    escape_md_cell,
    is_valid_xml_tag,
    read_text_lossless,
    sanitize_excel_sheet_name,
    unescape_md_cell,
)

if TYPE_CHECKING:
    import pandas as pd

_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?$")


def _split_md_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [unescape_md_cell(c) for c in re.split(r"(?<!\\)\|", stripped)]


def _records_to_df(records: list[Any]) -> pd.DataFrame:
    import pandas as pd

    if not records:
        return pd.DataFrame()
    if all(isinstance(r, dict) for r in records):
        cols: list[str] = []
        for r in records:
            for k in r.keys():
                ks = str(k)
                if ks not in cols:
                    cols.append(ks)
        normalized = []
        for r in records:
            row = {}
            for k in cols:
                v = r.get(k, "")
                if v is None:
                    row[k] = ""
                elif isinstance(v, (dict, list)):
                    row[k] = json.dumps(v, ensure_ascii=False)
                else:
                    row[k] = str(v)
            normalized.append(row)
        return pd.DataFrame(normalized, columns=cols, dtype=str)
    return pd.DataFrame({"value": ["" if v is None else str(v) for v in records]}, dtype=str)


def _load_xml_datasets(src: Path) -> dict[str, pd.DataFrame]:
    from lxml import etree

    parser = etree.XMLParser(
        recover=False,
        remove_comments=True,
        resolve_entities=False,
        no_network=True,
    )
    try:
        tree = etree.parse(str(src), parser)
    except (etree.XMLSyntaxError, ValueError, OSError) as exc:
        raise ConversionError(f"'{src.name}' is corrupted or contains invalid XML syntax.") from exc

    root = tree.getroot()
    if root is None:
        raise ConversionError(f"'{src.name}' contains no root XML element.")

    def _flatten_xml_node(el: Any, prefix: str, rec: dict[str, str], is_row_root: bool = False) -> None:
        """Recursively flatten XML attributes and nested children into dot-notation columns (FIX-10)."""
        if el.attrib:
            for ak, av in el.attrib.items():
                if not is_row_root and el.tag == "field" and ak == "name":
                    continue
                col = f"{prefix}.@{ak}" if prefix else f"@{ak}"
                rec[col] = str(av)

        children = list(el)
        if not children:
            if prefix:
                rec[prefix] = (el.text or "").strip() if el.text else ""
            return

        # Group child elements by tag/field-name to detect repeated sibling tags
        grouped: dict[str, list[Any]] = {}
        order: list[str] = []
        for ch in children:
            tag_name = ch.get("name") if ch.tag == "field" and ch.get("name") else str(ch.tag)
            if tag_name not in grouped:
                grouped[tag_name] = []
                order.append(tag_name)
            grouped[tag_name].append(ch)

        def _elem_to_obj(node: Any) -> Any:
            kids = list(node)
            if not kids and not node.attrib:
                return node.text or ""
            obj: dict[str, Any] = {}
            for ak, av in node.attrib.items():
                obj[f"@{ak}"] = av
            for k in kids:
                kt = str(k.tag)
                val = _elem_to_obj(k)
                if kt in obj:
                    if not isinstance(obj[kt], list):
                        obj[kt] = [obj[kt]]
                    obj[kt].append(val)
                else:
                    obj[kt] = val
            if (node.text or "").strip() and not obj:
                return node.text.strip()
            return obj

        for tag_name in order:
            items = grouped[tag_name]
            col_key = f"{prefix}.{tag_name}" if prefix else tag_name
            if len(items) > 1:
                rec[col_key] = json.dumps([_elem_to_obj(it) for it in items], ensure_ascii=False)
            else:
                ch = items[0]
                if list(ch) or (ch.attrib and not (ch.tag == "field" and set(ch.attrib.keys()) == {"name"})):
                    _flatten_xml_node(ch, col_key, rec, is_row_root=False)
                else:
                    rec[col_key] = ch.text or ""

    def _rows_from_container(container: Any) -> pd.DataFrame:
        records: list[dict[str, str]] = []
        for row_el in container:
            rec: dict[str, str] = {}
            if list(row_el) or row_el.attrib:
                _flatten_xml_node(row_el, "", rec, is_row_root=True)
            else:
                rec[str(row_el.tag)] = row_el.text or ""
            records.append(rec)
        return _records_to_df(records)

    sheets = root.findall("sheet")
    if sheets:
        datasets: dict[str, pd.DataFrame] = {}
        used: set[str] = set()
        for idx, sh in enumerate(sheets):
            name = sanitize_excel_sheet_name(sh.get("name") or f"Sheet{idx + 1}", used)
            datasets[name] = _rows_from_container(sh)
        return datasets

    return {src.stem: _rows_from_container(root)}


def _load_md_datasets(src: Path) -> dict[str, pd.DataFrame]:
    import pandas as pd

    text = read_text_lossless(src).replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    datasets: dict[str, pd.DataFrame] = {}
    used: set[str] = set()
    current_heading = src.stem
    i = 0
    n = len(lines)

    while i < n:
        stripped = lines[i].strip()
        if stripped.startswith("#"):
            current_heading = stripped.lstrip("#").strip() or src.stem
            i += 1
            continue
        if "|" in stripped and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1].strip()):
            headers = _split_md_row(stripped)
            rows: list[list[str]] = []
            i += 2
            while i < n and lines[i].strip() and "|" in lines[i]:
                vals = _split_md_row(lines[i])
                while len(vals) < len(headers):
                    vals.append("")
                rows.append(vals[: len(headers)])
                i += 1
            sheet_name = sanitize_excel_sheet_name(current_heading, used)
            datasets[sheet_name] = pd.DataFrame(rows, columns=headers, dtype=str)
            current_heading = f"Table_{len(datasets) + 1}"
            continue
        i += 1

    if not datasets:
        raise ConversionError(f"No Markdown pipe table found in {src.name}")
    return datasets


def load_datasets(src: Path, src_fmt: FileFormat) -> dict[str, pd.DataFrame]:
    """Load CSV, XLSX, JSON, XML, or MD tables into an ordered dict of sheet_name -> str DataFrame."""
    validate_readable_file(src)

    if src_fmt == FileFormat.CSV:
        import pandas as pd

        text = read_text_lossless(src)
        if not text.strip():
            raise ConversionError(f"'{src.name}' is empty or not a valid CSV file.")
        # FIX-09: Auto-detect CSV delimiter (, ; \t |) via csv.Sniffer with safe comma fallback
        delimiter = ","
        sample = "\n".join(text.splitlines()[:20])[:8192]
        if sample.strip():
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                if dialect.delimiter in (",", ";", "\t", "|"):
                    delimiter = dialect.delimiter
            except csv.Error:
                first_line = text.splitlines()[0]
                for cand in (";", "\t", "|"):
                    if first_line.count(cand) > first_line.count(","):
                        delimiter = cand
                        break
        try:
            df = pd.read_csv(StringIO(text), sep=delimiter, dtype=str, keep_default_na=False)
        except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeError, ValueError) as exc:
            raise ConversionError(f"'{src.name}' is empty or malformed CSV.") from exc
        return {src.stem: df}

    if src_fmt == FileFormat.XLSX:
        import pandas as pd
        from openpyxl.utils.exceptions import InvalidFileException

        try:
            raw_sheets = pd.read_excel(src, sheet_name=None, dtype=str, keep_default_na=False, engine="openpyxl")
        except (zipfile.BadZipFile, InvalidFileException, ValueError, KeyError, OSError) as exc:
            raise ConversionError(f"'{src.name}' is corrupted or not a valid XLSX workbook.") from exc
        return {str(name): df.fillna("").astype(str) for name, df in raw_sheets.items()}

    if src_fmt == FileFormat.JSON:
        try:
            data = json.loads(read_text_lossless(src))
        except json.JSONDecodeError as exc:
            raise ConversionError(
                f"'{src.name}' contains invalid JSON syntax (line {exc.lineno}, column {exc.colno})."
            ) from exc
        if isinstance(data, list):
            return {src.stem: _records_to_df(data)}
        if isinstance(data, dict):
            if data and all(isinstance(v, list) for v in data.values()):
                return {str(k): _records_to_df(v) for k, v in data.items()}
            return {src.stem: _records_to_df([data])}
        return {src.stem: _records_to_df([{"value": data}])}

    if src_fmt == FileFormat.XML:
        return _load_xml_datasets(src)

    if src_fmt == FileFormat.MD:
        return _load_md_datasets(src)

    raise ConversionError(f"Unsupported data source format: {src_fmt.label}")


def _write_xlsx(datasets: dict[str, pd.DataFrame], tmp: Path) -> None:
    """Write XLSX using sampled column widths and write_only streaming for >20,000-row sheets (FIX-11)."""
    import openpyxl

    large_mode = any(len(df) > 20_000 for df in datasets.values())
    wb = openpyxl.Workbook(write_only=large_mode)
    first = True
    used: set[str] = set()
    for raw_name, df in datasets.items():
        sheet_name = sanitize_excel_sheet_name(raw_name, used)
        if large_mode:
            ws = wb.create_sheet(title=sheet_name)
        else:
            ws = wb.active if first else wb.create_sheet(title=sheet_name)
            ws.title = sheet_name
            first = False

        headers = [str(c) for c in df.columns]
        if headers:
            ws.append(headers)
        for row in df.itertuples(index=False, name=None):
            ws.append(["" if v is None else str(v) for v in row])

        if not large_mode:
            sample_df = df.iloc[:1000]
            for col_idx, col_name in enumerate(headers, start=1):
                max_len = len(col_name)
                for r_val in sample_df.iloc[:, col_idx - 1].tolist():
                    max_len = max(max_len, len(str(r_val)))
                col_letter = openpyxl.utils.get_column_letter(col_idx)
                ws.column_dimensions[col_letter].width = min(max(max_len + 4, 10), 60)

    wb.save(str(tmp))


def _write_xml(datasets: dict[str, pd.DataFrame], tmp: Path) -> None:
    from lxml import etree

    multi = len(datasets) > 1
    root = etree.Element("workbook" if multi else "dataset")

    for sheet_name, df in datasets.items():
        container = etree.SubElement(root, "sheet", name=sheet_name) if multi else root
        headers = [str(c) for c in df.columns]
        for row in df.itertuples(index=False, name=None):
            row_el = etree.SubElement(container, "row")
            for col_name, val in zip(headers, row):
                text_val = "" if val is None else str(val)
                if is_valid_xml_tag(col_name):
                    cell_el = etree.SubElement(row_el, col_name)
                else:
                    cell_el = etree.SubElement(row_el, "field", name=col_name)
                cell_el.text = text_val

    xml_bytes = etree.tostring(root, xml_declaration=True, encoding="utf-8", pretty_print=True)
    tmp.write_bytes(xml_bytes)


def datasets_to_markdown(datasets: dict[str, pd.DataFrame]) -> str:
    sections: list[str] = []
    multi = len(datasets) > 1
    for sheet_name, df in datasets.items():
        headers = [escape_md_cell(c) for c in df.columns]
        if not headers:
            continue
        lines = []
        if multi:
            lines.append(f"## {sheet_name}\n")
        lines.append("| " + " | ".join(headers) + " |")
        lines.append("| " + " | ".join(["---"] * len(headers)) + " |")
        for row in df.itertuples(index=False, name=None):
            cells = [escape_md_cell("" if v is None else str(v)) for v in row]
            lines.append("| " + " | ".join(cells) + " |")
        sections.append("\n".join(lines))
    return "\n\n".join(sections) + ("\n" if sections else "")


def datasets_to_html(datasets: dict[str, pd.DataFrame], title: str = "") -> str:
    parts: list[str] = []
    multi = len(datasets) > 1
    for sheet_name, df in datasets.items():
        if multi:
            parts.append(f'<h2 dir="auto">{html_lib.escape(sheet_name)}</h2>')
        headers = "".join(f"<th>{html_lib.escape(str(c))}</th>" for c in df.columns)
        rows_html = [f"<tr>{headers}</tr>"]
        sample_text = " ".join(str(c) for c in df.columns)
        for row in df.itertuples(index=False, name=None):
            cells = "".join(f"<td>{html_lib.escape('' if v is None else str(v))}</td>" for v in row)
            rows_html.append(f"<tr>{cells}</tr>")
        d = detect_direction(sample_text)
        parts.append(f'<table dir="{d}">' + "".join(rows_html) + "</table>")

    return (
        "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\"/>"
        f"<title>{html_lib.escape(title)}</title>"
        "<style>"
        "body { font-family: 'Segoe UI', Tahoma, Arial, sans-serif; font-size: 10.5pt; color: #111318; margin: 20px; }"
        "h2 { font-family: 'Segoe UI', Tahoma, Arial, sans-serif; color: #111318; }"
        "table { border-collapse: collapse; width: 100%; margin: 10px 0; table-layout: fixed; word-wrap: break-word; }"
        "th, td { border: 1px solid #8A8F99; padding: 6px 8px; text-align: start; }"
        "table[dir=\"rtl\"] th, table[dir=\"rtl\"] td { text-align: right; }"
        "th { background: #ECEEF2; font-weight: bold; }"
        "</style></head><body>\n"
        + "\n".join(parts)
        + "\n</body></html>\n"
    )


def write_datasets(
    datasets: dict[str, pd.DataFrame],
    dst: Path,
    dst_fmt: FileFormat,
    options: ConversionOptions,
) -> list[Path]:
    """Write ordered datasets atomically to CSV, XLSX, JSON, XML, MD, HTML, TXT, or PDF."""
    with atomic_output_path(dst) as tmp:
        if dst_fmt == FileFormat.XLSX:
            _write_xlsx(datasets, tmp)
        elif dst_fmt == FileFormat.CSV:
            import pandas as pd

            combined = (
                pd.concat(list(datasets.values()), ignore_index=True)
                if len(datasets) > 1
                else next(iter(datasets.values()))
            )
            enc = "utf-8-sig" if options.csv_utf8_bom else "utf-8"
            sep = options.csv_delimiter if options.csv_delimiter in (",", ";", "\t", "|") else ","
            combined.to_csv(tmp, index=False, sep=sep, encoding=enc, lineterminator="\n")
        elif dst_fmt == FileFormat.JSON:
            json_fmt = (options.json_format or "pretty").lower()
            if json_fmt == "jsonl":
                lines_out: list[str] = []
                for name, df in datasets.items():
                    for rec in df.to_dict(orient="records"):
                        if len(datasets) > 1:
                            rec = {"_sheet": name, **rec}
                        lines_out.append(json.dumps(rec, ensure_ascii=False))
                tmp.write_text("\n".join(lines_out) + ("\n" if lines_out else ""), encoding="utf-8", newline="\n")
            else:
                if len(datasets) == 1:
                    payload: Any = next(iter(datasets.values())).to_dict(orient="records")
                else:
                    payload = {name: df.to_dict(orient="records") for name, df in datasets.items()}
                if json_fmt == "minified":
                    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                else:
                    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
                tmp.write_text(serialized + "\n", encoding="utf-8", newline="\n")
        elif dst_fmt == FileFormat.XML:
            _write_xml(datasets, tmp)
        elif dst_fmt == FileFormat.MD:
            tmp.write_text(datasets_to_markdown(datasets), encoding="utf-8", newline="\n")
        elif dst_fmt == FileFormat.HTML:
            tmp.write_text(datasets_to_html(datasets, title=dst.stem), encoding="utf-8", newline="\n")
        elif dst_fmt == FileFormat.TXT:
            chunks = []
            for _name, df in datasets.items():
                lines = ["\t".join(str(c) for c in df.columns)]
                for row in df.itertuples(index=False, name=None):
                    lines.append("\t".join("" if v is None else str(v) for v in row))
                chunks.append("\n".join(lines))
            tmp.write_text("\n\n".join(chunks) + "\n", encoding="utf-8", newline="\n")
        elif dst_fmt == FileFormat.PDF:
            from app.core.converters.document import render_html_to_pdf

            render_html_to_pdf(datasets_to_html(datasets, title=dst.stem), tmp)
        else:
            raise ConversionError(f"Unsupported data target format: {dst_fmt.label}")

    return [dst]


class DataConverter(BaseConverter):
    """Handles lossless tabular and structured data conversions."""

    def convert(
        self,
        src: Path,
        dst: Path,
        src_fmt: FileFormat,
        dst_fmt: FileFormat,
        options: ConversionOptions,
        cancel_event: threading.Event,
        progress_cb: ProgressCallback | None = None,
    ) -> list[Path]:
        check_cancelled(cancel_event)
        if progress_cb:
            progress_cb(15, f"Parsing {src.name}...")

        if src_fmt == dst_fmt:
            validate_readable_file(src)
            with atomic_output_path(dst) as tmp:
                shutil.copy2(src, tmp)
            if progress_cb:
                progress_cb(100, "Done")
            return [dst]

        datasets = load_datasets(src, src_fmt)
        check_cancelled(cancel_event)
        if progress_cb:
            progress_cb(65, f"Writing {dst_fmt.label}...")

        outputs = write_datasets(datasets, dst, dst_fmt, options)
        if src.stat().st_size > 5 * 1024 * 1024:
            del datasets
            gc.collect()
        if progress_cb:
            progress_cb(100, "Done")
        return outputs
