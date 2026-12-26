"""Writing logs, recognising every service's format, and following one request or mission."""

import json
import logging
import os
import shutil
import subprocess
import time
from datetime import UTC, datetime, timedelta

import pytest

from fake_models import FakeModels
from sentinel.check import run as run_checks
from sentinel.logs import ServiceLogs, bound, get_logger, timed
from sentinel.logs.reader import LogReader, Matcher, parse
from sentinel.logs.viewer import main as viewer


@pytest.fixture(autouse=True)
def restore_logging():
    yield
    ServiceLogs("tests", None).start()


def lines(path):
    return [json.loads(x) for x in path.read_text("utf-8").splitlines()]


def test_lines_carry_context_fields_and_timing(tmp_path):
    ServiceLogs("worker", tmp_path, instance="a1").start()
    log = get_logger("x")
    with bound(mission="m1"):
        log.info("Alert raised", severity="high")
        logging.getLogger("some.library").warning("plain %s", "message")
        with timed(log, "Summary written") as line:
            line["words"] = 12
        with pytest.raises(ValueError, match="no"), timed(log, "Review"):
            raise ValueError("no")
    log.info("After")
    first, library, summary, failed, after = lines(tmp_path / "worker-a1.jsonl")
    assert (first["event"], first["mission"], first["service"], first["instance"], first["severity"]) == ("Alert raised", "m1", "worker", "a1", "high")
    assert (library["event"], library["mission"], library["level"]) == ("plain message", "m1", "warning")
    assert summary["words"] == 12 and summary["ms"] >= 0
    assert failed["level"] == "warning" and failed["error"] == "ValueError: no"
    assert "mission" not in after


def test_secrets_never_reach_the_file(tmp_path):
    ServiceLogs("api", tmp_path, secrets=("hunter2hunter2", "")).start()
    log = get_logger("x")
    log.info("Connecting", api_key="abc", url="ws://root:hunter2hunter2@db")
    try:
        raise RuntimeError("login hunter2hunter2 refused")
    except RuntimeError:
        log.exception("Failed")
    text = (tmp_path / "api.jsonl").read_text()
    assert "hunter2" not in text and "abc" not in text and "RuntimeError" in text


def test_files_rotate_and_starting_twice_does_not_double_lines(tmp_path):
    logs = ServiceLogs("api", tmp_path, keep=2)
    logs.max_bytes = 2000
    logs.start()
    logs.start()
    for i in range(60):
        get_logger("x").info("Line", i=i)
    assert len(list(tmp_path.glob("api.jsonl*"))) == 3
    numbers = [x["i"] for x in lines(tmp_path / "api.jsonl")]
    assert numbers == sorted(set(numbers)) and numbers[-1] == 59


def test_an_unwritable_folder_does_not_stop_the_service(tmp_path):
    (tmp_path / "file").write_text("")
    ServiceLogs("api", tmp_path / "file" / "logs").start()
    get_logger("x").info("still running")


@pytest.mark.parametrize(("line", "level", "message", "fields"), [
    ("1:M 25 Dec 2026 12:00:00.123 * Ready to accept connections tcp", "info", "Ready to accept connections tcp", {}),
    ("1:M 25 Dec 2026 12:00:00.123 # WARNING Memory overcommit", "warning", "WARNING Memory overcommit", {}),
    ("1:M 25 Dec 2026 12:00:00.123 # Server initialized", "info", "Server initialized", {}),
    ("2026/12/25 12:00:00 [error] 29#29: *3 connect() failed", "error", "*3 connect() failed", {}),
    ('time=2026-12-25T12:00:00.123Z level=WARN source=sched.go:12 msg="model \\"x\\" is slow"', "warning", 'model "x" is slow', {"source": "sched.go:12"}),
    ('[GIN] 2026/12/25 - 12:00:00 | 404 |  1.2ms |  127.0.0.1 | POST     "/v1/chat/completions"', "warning", "Request", {"status": 404}),
    ("2026-12-25T12:00:00.123456Z  INFO surrealdb::net: Started web server on 0.0.0.0:8000", "info", "Started web server on 0.0.0.0:8000", {"logger": "surrealdb::net"}),
    ('{"timestamp":"2026-12-25T12:00:00.123456789Z","level":"ERROR","fields":{"message":"Disk full"},"target":"surrealdb"}', "error", "Disk full", {"target": "surrealdb"}),
])
def test_every_service_format_is_understood(line, level, message, fields):
    e = parse(line, "svc")
    assert (e.level, e.message, e.service) == (level, message, "svc")
    assert fields.items() <= e.fields.items()
    assert e.ts.replace(microsecond=0, tzinfo=None) == datetime(2026, 12, 25, 12)


@pytest.mark.parametrize("hours", [0, 5.5, -8])
def test_times_without_a_zone_are_placed_by_the_files_own_time(tmp_path, hours):
    """A container on UTC and a computer in India must still sort correctly."""
    path, wrote = tmp_path / "redis.log", datetime(2026, 12, 25, 12, 0, 40, tzinfo=UTC)
    local = [(wrote + timedelta(hours=hours, seconds=s)).strftime("%d %b %Y %H:%M:%S.000") for s in (-3600, 0)]
    path.write_text(f"1:M {local[0]} * Started\n1:M {local[1]} * Saved\n")
    os.utime(path, (wrote.timestamp() + 2,) * 2)
    assert [e.ts for e in LogReader(tmp_path).read()] == [wrote - timedelta(hours=1), wrote]


def test_unknown_lines_keep_the_time_of_the_line_before():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    assert parse("goroutine 1 [running]:", "ollama", now).ts == now
    assert parse("goroutine 1 [running]:", "ollama") is None and parse("  ", "ollama", now) is None
    assert parse('{"broken": ', "api", now).message == '{"broken":'


def test_reader_merges_filters_and_follows(tmp_path):
    (tmp_path / "redis.log").write_text("1:M 25 Dec 2026 12:00:01.000 * Ready\n")
    os.utime(tmp_path / "redis.log", (datetime(2026, 12, 25, 12, 0, 1, tzinfo=UTC).timestamp(),) * 2)
    (tmp_path / "worker-a.jsonl").write_text('{"ts":"2026-12-25T12:00:02Z","level":"error","event":"Boom","service":"worker","mission":"m1"}\n')
    (tmp_path / "api.jsonl.1").write_text('{"ts":"2026-12-25T12:00:00Z","level":"info","event":"Start","service":"api"}\n')
    (tmp_path / "notes.txt").write_text("not a log")
    reader = LogReader(tmp_path)
    assert [e.message for e in reader.read()] == ["Start", "Ready", "Boom"]
    assert reader.services() == ["api", "redis", "worker"]
    assert [e.message for e in reader.read(level="warning")] == ["Boom"]
    assert [e.message for e in reader.read(services=["redis"])] == ["Ready"]
    assert [e.message for e in reader.read(mission="m1")] == ["Boom"]
    assert [e.message for e in reader.read(text="boom")] == ["Boom"]
    assert reader.read(since=datetime(2026, 12, 25, 13, tzinfo=UTC)) == []

    seen = reader.ends()
    with (tmp_path / "redis.log").open("a") as f:
        f.write("1:M 25 Dec 2026 12:00:03.000 * Saved\n1:M 25 Dec 2026 12:00:04.000 * Half a li")
    keep = Matcher(set())
    assert [e.message for e in reader.follow(keep, seen)] == ["Saved"]
    with (tmp_path / "redis.log").open("a") as f:
        f.write("ne\n")
    assert [e.message for e in reader.follow(keep, seen)] == ["Half a line"]
    (tmp_path / "redis.log").write_text("1:M 25 Dec 2026 12:00:05.000 * New file\n")
    assert [e.message for e in reader.follow(keep, seen)] == ["New file"]


@pytest.mark.skipif(not shutil.which("redis-server"), reason="needs Redis")
def test_a_real_redis_log_is_understood(tmp_path):
    server = subprocess.Popen(["redis-server", "--port", "0", "--save", "", "--logfile", str(tmp_path / "redis.log")])
    time.sleep(0.5)
    server.terminate()
    server.wait()
    entries = LogReader(tmp_path).read()
    assert len(entries) > 3 and abs(entries[-1].ts - datetime.now(UTC)) < timedelta(minutes=1)


async def test_a_mission_and_a_request_can_be_followed(client, settings, capsys):
    m = await client.run("day")
    page = (await client.get("/api/logs", params={"mission": m["id"], "limit": 1000})).json()
    messages = [e["message"] for e in page["entries"]]
    assert messages.count("Alert raised") == 10 and {"Mission started", "Mission finished"} <= set(messages)
    assert page["services"] == ["api"]

    r = await client.get("/api/missions/nope", headers={"X-Request-ID": "trace-12345"})
    assert r.headers["X-Request-ID"] == "trace-12345"
    found = (await client.get("/api/logs", params={"request": "trace-12345"})).json()["entries"]
    assert [(e["level"], e["fields"]["status"], e["fields"]["path"]) for e in found] == [("warning", 404, "/api/missions/nope")]

    assert (await client.post("/api/logs/browser", json={"message": "x is undefined", "page": "watch"})).status_code == 204
    assert (await client.get("/api/logs", params={"service": "browser"})).json()["entries"][0]["message"] == "x is undefined"

    viewer(["--folder", str(settings.log_dir), "--mission", m["id"], "--contains", "finished", "--json"])
    assert json.loads(capsys.readouterr().out)["fields"]["frames"] == 217


async def test_logs_need_the_key_and_model_calls_are_logged(make_client, settings):
    settings.api_key = "a-long-access-key"
    with FakeModels() as fake:
        settings.llm_base_url = fake.url
        client = await make_client(settings)
        await client.run("day")
    assert (await client.get("/api/logs")).status_code == 401
    entries = (await client.get("/api/logs", headers={"X-API-Key": "a-long-access-key"}, params={"limit": 1000})).json()["entries"]
    messages = {e["message"] for e in entries}
    assert {"Model answered", "Alert reviewed"} <= messages
    assert "a-long-access-key" not in (settings.log_dir / "api.jsonl").read_text()


async def test_the_check_command(settings, capsys):
    settings.perception, settings.surreal_url = "vlm", "mem://"
    with FakeModels() as fake:
        settings.llm_base_url = fake.url
        assert await run_checks(settings)
    out = capsys.readouterr().out
    assert "it saw: Blue Ford F150" in out and "skipped" in out
    settings.llm_base_url = "http://127.0.0.1:9/v1"
    assert not await run_checks(settings)
    assert "FAILED" in (out := capsys.readouterr().out) and "ollama pull" in out
