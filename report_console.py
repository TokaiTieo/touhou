"""Keep offline command-line reports readable, including redirected Windows output."""

import json
from pathlib import Path


def print_report(report: dict, *, output: Path | None = None) -> None:
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text + "\n", encoding="utf-8")
    try:
        print(text)
    except UnicodeEncodeError:
        # A Windows pipe can be CP1252 even when the console handles Chinese.
        # JSON escapes preserve the values without changing the report file.
        print(json.dumps(report, ensure_ascii=True, indent=2))
