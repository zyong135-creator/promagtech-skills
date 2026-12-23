"""Read numerical tables from single-page DPG10 PDF exports."""

import argparse
import json
import re
from decimal import Decimal
from pathlib import Path

from pypdf import PdfReader


EXPORT = re.compile(
    r"DPG10 Power Choke Tester\s+"
    r"D\.U\.T\.:\s*(?P<dut>.*?)\s+"
    r"Inspector:\s*(?P<inspector>.*?)\s*"
    r"Date:\s*(?P<date>[^\r\n]+)\s+"
    r"Parameters:\s*(?P<parameters>[^\r\n]+)\s+"
    r"Resistance \[Ohm\]:\s*(?P<resistance>[0-9]+(?:\.[0-9]+)?)\s+"
    r"(?P<points>[\d.+\s-]+?)\s+"
    r"Remarks:\s*(?P<remarks>.*?)\s*",
    re.DOTALL,
)
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)")


def read_export(path: Path) -> dict:
    reader = PdfReader(path)
    if len(reader.pages) != 1:
        raise ValueError("expected a single-page DPG10 export")

    match = EXPORT.fullmatch(reader.pages[0].extract_text().strip())
    if not match:
        raise ValueError("unrecognized DPG10 text layout; inspect the rendered PDF")

    fields = match.groupdict()
    values = fields.pop("points").split()
    if len(values) < 4 or len(values) % 2 or not all(NUMBER.fullmatch(value) for value in values):
        raise ValueError("expected complete current and inductance pairs")

    currents = [Decimal(current) for current in values[::2]]
    if any(a >= b for a, b in zip(currents, currents[1:])):
        raise ValueError("current points are duplicated or out of order")

    return {
        "source_file": path.name,
        "dut": fields["dut"],
        "inspector": fields["inspector"],
        "test_datetime": fields["date"],
        "parameters": fields["parameters"],
        "resistance_ohm_displayed": fields["resistance"],
        "remarks": fields["remarks"],
        "points": [
            {"current_a": current, "incremental_inductance_uh": inductance}
            for current, inductance in zip(values[::2], values[1::2])
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Read selected DPG10 PDFs as JSON. Decimal values retain their source text."
    )
    parser.add_argument("pdfs", nargs="+", type=Path)
    args = parser.parse_args()
    records = []
    for path in args.pdfs:
        try:
            records.append(read_export(path))
        except Exception as error:
            parser.exit(1, f"{path}: {error}\n")
    print(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()

