"""The log lines must be readable by the analyst's log viewer."""

import json
import logging
from pathlib import Path

from airllm_server.logs import set_up


def test_lines_match_the_other_services(tmp_path: Path) -> None:
    set_up(str(tmp_path))
    logging.getLogger("x").info("Model answered", extra={"seconds": 3.5})
    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("x").exception("Failed")
    first, second = (json.loads(line) for line in (tmp_path / "airllm.jsonl").read_text().splitlines())
    assert (first["service"], first["level"], first["event"], first["seconds"]) == ("airllm", "info", "Model answered", 3.5)
    assert "ValueError: boom" in second["exception"] and first["ts"].endswith("+00:00")
