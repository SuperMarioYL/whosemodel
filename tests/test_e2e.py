"""End-to-end: calibrate on the official persona, then check both personas.

This is the recorded offline demo path, compressed into one test. Both servers
run in-process on ephemeral ports; nothing touches the network.
"""

from __future__ import annotations

import importlib.util
import json
import threading
from pathlib import Path

import pytest

from whosemodel.battery import build_probes, run_battery
from whosemodel.cli import main
from whosemodel.transport import Completion, Transport, TransportError, Usage

MOCK_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "mock_relay.py"
_spec = importlib.util.spec_from_file_location("whosemodel_mock_relay", MOCK_PATH)
assert _spec and _spec.loader
mock_relay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mock_relay)
mock_relay.QUIET = True


@pytest.fixture()
def relays():
    servers = {}
    for persona in ("official", "swapped"):
        server = mock_relay.build_server(persona)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers[persona] = server
    yield {
        name: f"http://127.0.0.1:{server.server_address[1]}/v1"
        for name, server in servers.items()
    }
    for server in servers.values():
        server.shutdown()
        server.server_close()


def _calibrate(relays, profile_path: Path) -> int:
    return main(
        [
            "calibrate",
            "--base-url",
            relays["official"],
            "--key",
            "mock",
            "--model",
            "deepseek-flash",
            "-o",
            str(profile_path),
        ]
    )


def _check(relays, persona: str, profile_path: Path, *extra: str) -> int:
    return main(
        [
            "check",
            "--base-url",
            relays[persona],
            "--key",
            "mock",
            "--model",
            "deepseek-flash",
            "--profile",
            str(profile_path),
            *extra,
        ]
    )


def test_calibrate_writes_all_four_families(relays, tmp_path, capsys) -> None:
    profile_path = tmp_path / "profiles" / "deepseek-mock.json"
    assert _calibrate(relays, profile_path) == 0
    capsys.readouterr()

    document = json.loads(profile_path.read_text(encoding="utf-8"))
    assert set(document["families"]) == {"tokenizer", "special", "thinking", "behaviour"}
    assert len(document["families"]["tokenizer"]["units"]) == 6
    assert len(document["families"]["special"]["tokens"]) == 3
    behaviour = document["families"]["behaviour"]["prompts"]
    assert len(behaviour) == 4
    assert all(
        text.strip() for entry in behaviour.values() for text in entry["samples"]
    )
    assert document["id_source"] == "server"
    assert {token["literal"] for token in document["control_tokens"]} == {
        "<｜User｜>",
        "<|EOT|>",
        "<think>",
    }
    assert document["noise_floor"]["tokenizer"] >= 0.02


def test_official_persona_matches_and_swapped_does_not(relays, tmp_path, capsys) -> None:
    profile_path = tmp_path / "profiles" / "deepseek-mock.json"
    assert _calibrate(relays, profile_path) == 0
    capsys.readouterr()

    assert _check(relays, "official", profile_path) == 0
    official_card = capsys.readouterr().out
    assert "判定  一致" in official_card

    assert _check(relays, "swapped", profile_path) == 1
    swapped_card = capsys.readouterr().out
    assert "判定  不符" in swapped_card
    assert swapped_card.count("超阈") == 4
    for label in ("分词", "特殊 token", "思考形状", "行为相似"):
        assert label in swapped_card


def test_json_card_and_mapping_warning(relays, tmp_path, capsys) -> None:
    profile_path = tmp_path / "profiles" / "deepseek-mock.json"
    assert _calibrate(relays, profile_path) == 0
    capsys.readouterr()

    assert _check(relays, "official", profile_path, "--json") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == "whosemodel.card/v1"
    assert payload["verdict"] == "match"
    assert payload["mapping_warning"] is False
    assert payload["profile"]["digest"].startswith("sha256:")

    code = main(
        [
            "check",
            "--base-url",
            relays["official"],
            "--key",
            "mock",
            "--model",
            "deepseek-v4-flash",
            "--profile",
            str(profile_path),
            "--json",
        ]
    )
    legacy = json.loads(capsys.readouterr().out)
    assert code == 0
    assert legacy["mapping_warning"] is True
    assert legacy["driving_families"] == ["behaviour"]
    assert legacy["verdict"] == "match"


def test_stream_error_surfaces_as_a_transport_error(relays) -> None:
    # A failing streaming request must be reported as an endpoint error, not as
    # an unread-response traceback: the parser has not consumed the body yet.
    with Transport(relays["official"], "mock") as transport:
        with pytest.raises(TransportError, match="400"):
            transport.chat([], model="deepseek-flash", stream=True)


def test_glm_calibration_records_user_supplied_id(relays, tmp_path, capsys) -> None:
    # GLM/DashScope publish no model list endpoint: --model is the source of
    # truth and the profile records id_source: user plus the thinking opt-in.
    profile_path = tmp_path / "profiles" / "glm.json"
    code = main(
        [
            "calibrate",
            "--base-url",
            relays["official"],
            "--key",
            "mock",
            "--model",
            "glm-5.3",
            "-o",
            str(profile_path),
        ]
    )
    assert code == 0
    capsys.readouterr()
    document = json.loads(profile_path.read_text(encoding="utf-8"))
    assert document["model_id"] == "glm-5.3"
    assert document["id_source"] == "user"
    assert document["thinking_optin"] == {
        "thinking": {"type": "enabled"},
        "reasoning_effort": "high",
    }


def test_unknown_model_id_is_a_usage_error(relays, tmp_path, capsys) -> None:
    profile_path = tmp_path / "profiles" / "never.json"
    code = main(
        [
            "calibrate",
            "--base-url",
            relays["official"],
            "--key",
            "mock",
            "--model",
            "deepseek-chat",
            "-o",
            str(profile_path),
        ]
    )
    assert code == 3
    assert not profile_path.exists()
    assert "可用 id" in capsys.readouterr().err


class _RecordingTransport(Transport):
    """Records the JSON body the battery sends instead of making an HTTP call."""

    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:9/v1", "mock")
        self.bodies: list[dict] = []

    def _completion(self) -> Completion:
        return Completion(
            text="ok",
            reasoning="",
            reasoning_field=None,
            reasoning_before_content=None,
            usage=Usage(prompt_tokens=1, completion_tokens=1),
            usage_chunk_empty_choices=None,
        )

    def _chat_once(self, url: str, body: dict) -> Completion:
        self.bodies.append(body)
        return self._completion()

    def _chat_stream(self, url: str, body: dict) -> Completion:
        self.bodies.append(body)
        return self._completion()


@pytest.mark.parametrize(
    ("vendor", "optin"),
    [
        ("qwen", {"enable_thinking": True}),
        ("glm", {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}),
    ],
)
def test_thinking_optin_reaches_the_request_body(vendor: str, optin: dict) -> None:
    # The opt-in is only useful if it lands in the JSON body, so assert the body
    # rather than the profile that stores it.
    probes = build_probes(vendor)
    thinking = [spec for spec in probes if spec.family == "thinking"]
    transport = _RecordingTransport()
    run_battery(transport, f"{vendor}-model", thinking)
    assert len(transport.bodies) == len(thinking)
    for body in transport.bodies:
        for key, value in optin.items():
            assert body[key] == value
        assert body["temperature"] == 0.0

    others = [spec for spec in probes if spec.family != "thinking"]
    transport = _RecordingTransport()
    run_battery(transport, f"{vendor}-model", others)
    assert transport.bodies
    for body in transport.bodies:
        for key in optin:
            assert key not in body


def test_vendor_without_optin_sends_no_thinking_fields() -> None:
    transport = _RecordingTransport()
    thinking = [spec for spec in build_probes("deepseek") if spec.family == "thinking"]
    run_battery(transport, "deepseek-flash", thinking)
    assert transport.bodies
    for body in transport.bodies:
        assert "thinking" not in body
        assert "enable_thinking" not in body
        assert "reasoning_effort" not in body
