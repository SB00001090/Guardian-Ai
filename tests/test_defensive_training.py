"""Defensive training loop: bridge exchange, repair, brain memory, and 24/7 stop."""

from __future__ import annotations

import json
import signal
from pathlib import Path

import pytest

from monster_ai.modules.guardian.brain.memory import BrainMemory
from monster_ai.modules.guardian.defensive_training import (
    BUILTIN_CHECK_NAMES,
    SCHEMA,
    CheckResult,
    DefensiveTrainingLoop,
    TrainingAlreadyRunning,
    bounded_interval,
    default_heal,
    load_policy,
    main,
    policy_is_intact,
    required_policy,
    resolve_bridge,
    write_policy,
)
import monster_ai.modules.guardian.defensive_training as training


@pytest.fixture(autouse=True)
def isolate_system_bridge(tmp_path, monkeypatch):
    missing = tmp_path / "no-such-bridge"
    monkeypatch.setattr(training, "PCMCLAW_INBOX", missing / "pcm-in")
    monkeypatch.setattr(training, "PCMCLAW_OUTBOX", missing / "pcm-out")
    monkeypatch.setattr(training, "MONSTERGUARD_INBOX", missing / "mg-in")
    monkeypatch.setattr(training, "MONSTERGUARD_OUTBOX", missing / "mg-out")
    monkeypatch.delenv("GUARDIAN_BRIDGE_INBOX", raising=False)
    monkeypatch.delenv("GUARDIAN_BRIDGE_OUTBOX", raising=False)
    monkeypatch.delenv("GUARDIAN_ROLE", raising=False)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def make_loop(
    tmp_path: Path,
    *,
    role: str = "local",
    inbox: Path | None = None,
    outbox: Path | None = None,
    sleeper=None,
    heal=None,
    peer_wait: float = 0,
    extra_checks=None,
    pid_alive_fn=None,
) -> DefensiveTrainingLoop:
    data = tmp_path / "guardian"
    kwargs = {
        "inbox": inbox or (data / "bridge" / "inbox"),
        "outbox": outbox or (data / "bridge" / "outbox"),
        "role": role,
        "peer_wait_seconds": peer_wait,
        "environ": {},
        "heal": (lambda: {"checks": 1, "recoveries": 0}) if heal is None else heal,
    }
    if sleeper is not None:
        kwargs["sleeper"] = sleeper
    if extra_checks is not None:
        kwargs["extra_checks"] = extra_checks
    if pid_alive_fn is not None:
        kwargs["pid_alive_fn"] = pid_alive_fn
    return DefensiveTrainingLoop(tmp_path, data, **kwargs)


def test_interval_is_bounded():
    assert bounded_interval(60) == 60
    assert bounded_interval(0) == 1
    assert bounded_interval(-5) == 1
    assert bounded_interval("nope") == 60


def test_single_cycle_writes_memory_and_reports_missing_peer(tmp_path):
    sleeps: list[float] = []
    loop = make_loop(tmp_path, sleeper=lambda seconds: sleeps.append(seconds))
    result = loop.run_cycle()

    assert sleeps == []
    assert result["ok"] is True
    assert result["action"] == "allow"
    assert result["peer_status"] == "absent"
    assert result["bridge"] == "custom"
    assert result["mode"] == "cycle"
    assert {item["name"] for item in result["checks"]} == set(BUILTIN_CHECK_NAMES)
    assert all(item["ok"] for item in result["checks"])
    rows = read_jsonl(loop.memory.path)
    assert rows[0]["channel"] == "defensive_training"
    assert rows[0]["rules_version"]
    published = list(loop.bridge.outbox.glob("defensive-*.json"))
    assert len(published) == 1
    body = published[0].read_text(encoding="utf-8")
    assert "../" not in body
    assert "<script" not in body
    assert "轉帳驗證" not in body
    assert json.loads(body)["schema"] == SCHEMA


def test_two_sides_exchange_findings(tmp_path):
    a_in, a_out = tmp_path / "a-in", tmp_path / "a-out"
    b_in, b_out = tmp_path / "b-in", tmp_path / "b-out"
    side_a = make_loop(tmp_path / "a", role="pcmclaw", inbox=a_in, outbox=a_out)
    side_b = make_loop(tmp_path / "b", role="monsterguard", inbox=b_in, outbox=b_out)

    first = side_a.run_cycle()
    side_b.run_cycle()
    assert first["peer_status"] == "absent"

    for src, dst in ((a_out, b_in), (b_out, a_in)):
        dst.mkdir(parents=True, exist_ok=True)
        for path in src.glob("defensive-*.json"):
            (dst / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")

    again = side_a.run_cycle()
    back = side_b.run_cycle()
    assert again["peer_status"] == "received"
    assert again["peer_role"] == "monsterguard"
    assert back["peer_status"] == "received"
    assert back["peer_role"] == "pcmclaw"
    assert len(read_jsonl(side_a.memory.path)) == 2


def test_hostile_peer_file_cannot_inject_findings(tmp_path):
    inbox = tmp_path / "in"
    outbox = tmp_path / "out"
    inbox.mkdir()
    (inbox / "defensive-broken.json").write_text("{", encoding="utf-8")
    (inbox / "note.json").write_text(json.dumps({"secret": "user@example.com"}), encoding="utf-8")
    (inbox / "defensive-local.json").write_text(
        json.dumps({"schema": SCHEMA, "role": "local", "ok": False, "failures": ["policy_intact"]}),
        encoding="utf-8",
    )
    (inbox / "defensive-peer.json").write_text(
        json.dumps(
            {
                "schema": SCHEMA,
                "role": "monsterguard",
                "ok": False,
                "failures": ["policy_intact", "../", "user@example.com"],
                "secret": "user@example.com",
            }
        ),
        encoding="utf-8",
    )
    loop = make_loop(tmp_path, role="local", inbox=inbox, outbox=outbox)
    result = loop.run_cycle()

    assert result["peer_status"] == "received"
    assert result["peer_failures"] == ["policy_intact"]
    assert "user@example.com" not in loop.memory.path.read_text(encoding="utf-8")
    assert (inbox / "note.json").is_file()


def test_policy_drift_uses_repair_path_once(tmp_path):
    calls = {"n": 0}

    def heal():
        calls["n"] += 1
        return {"checks": calls["n"], "recoveries": 0}

    loop = make_loop(tmp_path, heal=heal)
    bad = required_policy()
    bad["firewall_enabled"] = False
    write_policy(loop.policy_path, bad)

    first = loop.run_cycle()
    assert first["action"] == "repair"
    assert first["risk_level"] == "high"
    assert first["text"] is None
    assert first["ok"] is True
    assert "policy_intact" in first["reasons"]
    assert policy_is_intact(load_policy(loop.policy_path))
    assert calls["n"] == 1
    repaired = next(item for item in first["checks"] if item["name"] == "policy_intact")
    assert repaired["ok"] is True
    actions = first["repairs"][0]["actions"]
    assert actions == ["policy_restore", "vulnerability_log", "error_learning", "self_heal"]
    log = (loop.data_dir / "logs" / "vulnerability_log.txt").read_text(encoding="utf-8")
    assert "defensive_training_failure" in log
    assert "policy_intact" in log
    cases = (loop.data_dir / "error_learning" / "cases.jsonl").read_text(encoding="utf-8")
    assert "policy_intact" in cases

    second = loop.run_cycle()
    assert second["action"] == "allow"
    assert calls["n"] == 1
    rows = read_jsonl(loop.memory.path)
    assert len(rows) == 2
    assert {item["name"] for item in rows[1]["checks"]} == set(BUILTIN_CHECK_NAMES)


def test_each_cycle_runs_checks_and_sleeps_between_them(tmp_path):
    sleeps: list[float] = []
    calls = {"n": 0}

    def extra():
        calls["n"] += 1
        return CheckResult("custom_ok", True)

    loop = make_loop(tmp_path, sleeper=lambda seconds: sleeps.append(seconds), extra_checks=[extra])
    results = loop.run(cycles=2, interval_seconds=1)

    assert len(results) == 2
    assert calls["n"] == 2
    assert sum(sleeps) >= 1
    assert all("scam_rules_loaded" in {item["name"] for item in result["checks"]} for result in results)


def test_custom_failure_and_heal_error_are_recorded(tmp_path):
    def boom():
        raise RuntimeError("nope")

    loop = make_loop(tmp_path, heal=boom, extra_checks=[lambda: CheckResult("custom_fail", False)])
    result = loop.run_cycle()

    assert result["ok"] is False
    assert "custom_fail" in result["reasons"]
    assert "self_heal_error" in result["repairs"][0]["actions"]
    stored = loop.memory.path.read_text(encoding="utf-8")
    assert "nope" not in stored
    assert "RuntimeError" not in stored


def test_forever_runs_every_cycle_until_stop(tmp_path):
    sleeps: list[float] = []
    loop = make_loop(tmp_path, sleeper=lambda seconds: sleeps.append(seconds))
    seen = {"n": 0}
    original = loop.run_cycle

    def wrapped(*, mode: str = "cycle"):
        seen["n"] += 1
        result = original(mode=mode)
        if seen["n"] >= 2:
            loop.request_stop()
        return result

    loop.run_cycle = wrapped
    outcome = loop.run_forever(interval_seconds=60)

    assert outcome["cycles"] == 2
    assert outcome["interval_seconds"] == 60
    assert sum(sleeps) >= 60
    rows = read_jsonl(loop.memory.path)
    assert [row["mode"] for row in rows] == ["24/7", "24/7"]
    assert all(any(item["name"] == "policy_intact" and item["ok"] for item in row["checks"]) for row in rows)
    state = json.loads(loop.state_path.read_text(encoding="utf-8"))
    assert state["running"] is False
    assert not loop.pid_path.exists()


def test_stop_during_interval_ends_the_loop(tmp_path):
    loop = make_loop(tmp_path)
    loop._sleeper = lambda _seconds: loop.request_stop()
    outcome = loop.run_forever(interval_seconds=0)
    assert outcome["cycles"] == 1
    assert outcome["interval_seconds"] == 1
    assert loop.stop_path.is_file()
    assert json.loads(loop.state_path.read_text(encoding="utf-8"))["running"] is False


def test_running_pid_refuses_a_second_loop(tmp_path):
    loop = make_loop(tmp_path, pid_alive_fn=lambda pid: pid == 4242)
    loop.pid_path.parent.mkdir(parents=True)
    loop.pid_path.write_text(json.dumps({"pid": 4242}), encoding="utf-8")
    before = loop.pid_path.read_text(encoding="utf-8")

    with pytest.raises(TrainingAlreadyRunning) as caught:
        loop.run_forever()

    assert caught.value.pid == 4242
    assert loop.pid_path.read_text(encoding="utf-8") == before
    assert not loop.memory.path.exists()


def test_stale_pid_allows_a_new_loop(tmp_path):
    loop = make_loop(tmp_path, pid_alive_fn=lambda _pid: False)
    loop.pid_path.parent.mkdir(parents=True, exist_ok=True)
    loop.pid_path.write_text(json.dumps({"pid": 99999}), encoding="utf-8")
    loop._sleeper = lambda _seconds: loop.request_stop()
    outcome = loop.run_forever(interval_seconds=60)
    assert outcome["cycles"] == 1
    assert not loop.pid_path.exists()


def test_prune_leaves_unrelated_json(tmp_path):
    inbox = tmp_path / "in"
    inbox.mkdir()
    (inbox / "note.json").write_text("{}\n", encoding="utf-8")
    for index in range(25):
        (inbox / f"defensive-monsterguard-c{index}-1700000000.json").write_text("{}\n", encoding="utf-8")
    loop = make_loop(tmp_path, inbox=inbox, outbox=tmp_path / "out")
    loop.prune(inbox)
    assert (inbox / "note.json").is_file()
    assert len(list(inbox.glob("defensive-*.json"))) == 20


def test_memory_masks_personal_data_and_drops_high_risk_text(tmp_path):
    memory = BrainMemory(tmp_path / "memory.jsonl")
    memory.append(
        {
            "ts": 1,
            "role": "local",
            "cycle_id": "c1-1700000000",
            "risk_level": "low",
            "action": "allow",
            "text": "mail user@example.com",
            "ok": True,
            "checks": [{"name": "scam_rules_loaded", "ok": True}, {"name": "not valid", "ok": True}],
        }
    )
    memory.append(
        {
            "ts": 2,
            "risk_level": "high",
            "action": "repair",
            "reasons": ["policy_intact", "user@example.com"],
            "text": "user@example.com",
            "ok": False,
            "cycle_id": "c2-1700000001",
        }
    )
    raw = (tmp_path / "memory.jsonl").read_text(encoding="utf-8")
    assert "user@example.com" not in raw
    assert "[email]" in raw
    rows = read_jsonl(tmp_path / "memory.jsonl")
    assert rows[0]["cycle_id"] == "c1-1700000000"
    assert rows[0]["checks"] == [{"name": "scam_rules_loaded", "ok": True}]
    assert rows[1]["text"] is None
    assert rows[1]["reasons"] == ["policy_intact"]


def test_resolve_bridge_prefers_existing_pcmclaw_folders(tmp_path, monkeypatch):
    inbox = tmp_path / "sandbox-in"
    outbox = tmp_path / "sandbox-out"
    inbox.mkdir()
    outbox.mkdir()
    monkeypatch.setattr(training, "PCMCLAW_INBOX", inbox)
    monkeypatch.setattr(training, "PCMCLAW_OUTBOX", outbox)
    bridge = resolve_bridge(tmp_path / "data", environ={})
    assert bridge.kind == "pcmclaw"
    assert bridge.role == "pcmclaw"
    assert bridge.manage_dirs is False
    assert bridge.inbox == inbox


def test_resolve_bridge_uses_env_then_local(tmp_path):
    env_bridge = resolve_bridge(
        tmp_path / "data",
        environ={
            "GUARDIAN_BRIDGE_INBOX": str(tmp_path / "in"),
            "GUARDIAN_BRIDGE_OUTBOX": str(tmp_path / "out"),
            "GUARDIAN_ROLE": "monsterguard",
        },
    )
    assert env_bridge.role == "monsterguard"
    assert env_bridge.inbox == tmp_path / "in"

    local = resolve_bridge(tmp_path / "data", environ={})
    assert local.kind == "local"
    assert local.inbox == tmp_path / "data" / "bridge" / "inbox"


def test_default_heal_keeps_remote_checks_off(tmp_path):
    result = default_heal(tmp_path)
    assert result["checks"] >= 1
    assert result["check_discord"] is False
    assert result["check_monsterlock"] is False
    assert result["check_ollama"] is False
    assert result["check_api"] is False
    assert result["auto_recover_monsterlock"] is False


def test_cli_stop_and_status_do_not_train(tmp_path, capsys):
    data = tmp_path / "g"
    code = main(["--root", str(tmp_path), "--data-dir", str(data), "--status"])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["running"] is False

    code = main(["--root", str(tmp_path), "--data-dir", str(data), "--stop"])
    assert code == 0
    stopped = json.loads(capsys.readouterr().out)
    assert stopped["stopped"] is True
    assert (data / "defense" / "training.stop").is_file()
    assert not (data / "brain" / "memory.jsonl").exists()


def test_cli_one_cycle_and_invalid_role(tmp_path, capsys):
    data = tmp_path / "g"
    code = main(["--root", str(tmp_path), "--data-dir", str(data), "--peer-wait", "0"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["role"] == "local"
    assert payload["bridge"] == "local"
    assert payload["peer_status"] == "absent"
    assert payload["mode"] == "cycle"
    assert payload["interval_seconds"] == 60
    assert "local bridge" in payload["note"]
    rows = read_jsonl(data / "brain" / "memory.jsonl")
    assert {item["name"] for item in rows[0]["checks"]} == set(BUILTIN_CHECK_NAMES)
    assert (data / "bridge" / "outbox").is_dir()

    code = main(["--root", str(tmp_path), "--data-dir", str(data), "--role", "Bad Role"])
    assert code == 2
    assert json.loads(capsys.readouterr().out)["error"] == "invalid_role"


@pytest.mark.parametrize("flag", ["--forever", "--24-7"])
def test_cli_forever_flag_uses_continuous_runner(tmp_path, monkeypatch, capsys, flag):
    def fake_forever(self, interval_seconds):
        del self
        return {
            "cycles": 1,
            "interval_seconds": bounded_interval(interval_seconds),
            "last": {
                "ok": True,
                "peer_status": "absent",
                "reasons": [],
                "bridge": "local",
                "role": "local",
            },
        }

    monkeypatch.setattr(DefensiveTrainingLoop, "run_forever", fake_forever)
    before = signal.getsignal(signal.SIGINT)
    code = main(
        [
            "--root",
            str(tmp_path),
            "--data-dir",
            str(tmp_path / "g"),
            flag,
            "--interval",
            "45",
            "--peer-wait",
            "0",
        ]
    )
    after = signal.getsignal(signal.SIGINT)
    assert code == 0
    assert after == before
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "24/7"
    assert payload["interval_seconds"] == 45


def test_cli_clamps_interval_between_cycles(tmp_path, monkeypatch, capsys):
    seen: dict[str, float] = {}

    def fake_wait(self, seconds):
        del self
        seen["seconds"] = seconds

    monkeypatch.setattr(DefensiveTrainingLoop, "wait_interval", fake_wait)
    code = main(
        [
            "--root",
            str(tmp_path),
            "--data-dir",
            str(tmp_path / "g"),
            "--inbox",
            str(tmp_path / "in"),
            "--outbox",
            str(tmp_path / "out"),
            "--cycles",
            "2",
            "--interval",
            "0",
            "--peer-wait",
            "0",
        ]
    )
    assert code == 0
    assert seen["seconds"] == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["cycles"] == 2
    assert payload["interval_seconds"] == 1


def test_cli_refuses_a_live_trainer(tmp_path, monkeypatch, capsys):
    def ensure(self):
        del self
        raise TrainingAlreadyRunning(4242)

    monkeypatch.setattr(DefensiveTrainingLoop, "ensure_not_running", ensure)
    code = main(["--root", str(tmp_path), "--data-dir", str(tmp_path / "g"), "--peer-wait", "0"])
    assert code == 2
    body = json.loads(capsys.readouterr().out)
    assert body["error"] == "already_running"
    assert body["pid"] == 4242
    assert not (tmp_path / "g" / "brain" / "memory.jsonl").exists()
