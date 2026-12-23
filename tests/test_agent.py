"""Tests for LyraAgent conversation loop, per-turn language anchoring, and keep_alive."""

from pathlib import Path

from lyra.agent import LyraAgent
from lyra.config import LyraConfig, build_system_prompt
from lyra.tools import ToolExecutor


class FakeClient:
    """Deterministic mock Ollama client for testing tool loops and errors."""

    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []

    def chat(self, model: str, messages: list[dict], tools: list[dict]) -> object:
        self.calls.append({"model": model, "messages": messages, "tools": tools})
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def test_agent_single_turn_bilingual(tmp_path: Path) -> None:
    cfg = LyraConfig(memory_file=tmp_path / "mem.txt")
    executor = ToolExecutor(memory_file=cfg.memory_file, confirm_fn=lambda n, a: True)
    client = FakeClient(
        [
            {"message": {"content": "Halo! Ada yang bisa aku bantu?", "tool_calls": []}},
        ]
    )
    agent = LyraAgent(config=cfg, executor=executor, client=client)

    reply, lang = agent.chat("Halo Lyra")
    assert "Halo!" in reply
    assert lang == "id"


def test_agent_multi_step_tool_call_with_json_string_args(tmp_path: Path) -> None:
    cfg = LyraConfig(memory_file=tmp_path / "mem.txt")
    executor = ToolExecutor(memory_file=cfg.memory_file, confirm_fn=lambda n, a: True)
    client = FakeClient(
        [
            {
                "message": {
                    "content": "",
                    "tool_calls": [
                        {
                            "function": {
                                "name": "remember_fact",
                                "arguments": '{"fact": "Cylast likes espresso"}',
                            }
                        }
                    ],
                }
            },
            {
                "message": {
                    "content": "Got it, I'll remember you like espresso.",
                    "tool_calls": [],
                }
            },
        ]
    )
    agent = LyraAgent(config=cfg, executor=executor, client=client)

    events: list[tuple[str, dict, str]] = []
    reply, lang = agent.chat(
        "Remember that I like espresso",
        on_tool_event=lambda name, args, res: events.append((name, args, res)),
    )

    assert "espresso" in reply
    assert lang == "en"
    assert len(events) == 1
    assert events[0][0] == "remember_fact"
    assert "Remembered: Cylast likes espresso" == events[0][2]


def test_agent_handles_ollama_connection_error(tmp_path: Path) -> None:
    cfg = LyraConfig(memory_file=tmp_path / "mem.txt")
    executor = ToolExecutor(memory_file=cfg.memory_file, confirm_fn=lambda n, a: True)
    client = FakeClient([ConnectionError("Connection refused")])
    agent = LyraAgent(config=cfg, executor=executor, client=client)

    reply, _ = agent.chat("Hello")
    assert "ollama serve" in reply


def test_system_prompt_includes_creator_and_friend_persona() -> None:
    prompt = build_system_prompt("[2026-11-23] My creator and user is Cylast.")
    assert "Cylast" in prompt
    assert "open_app" in prompt
    assert "search_web" in prompt
    assert "safari_control" in prompt
    assert "whatsapp_send" in prompt
    assert "desktop_control" in prompt
    assert "read_file" in prompt
    assert "write_file" in prompt
    assert "remember_fact" in prompt
    assert "delegate_to_antigravity" in prompt
    assert "no emojis by default" in prompt.lower()


def test_agent_switches_language_per_turn_and_passes_keep_alive(tmp_path: Path) -> None:
    class AwareClient:
        def __init__(self) -> None:
            self.seen_system: list[str] = []
            self.seen_keep_alive: list[str] = []
            self.seen_think: list[bool] = []

        def chat(
            self,
            model: str,
            messages: list[dict],
            tools: list[dict],
            think: bool = True,
            keep_alive: str = "",
        ) -> dict:
            del model, tools
            self.seen_system.append(messages[0]["content"])
            self.seen_think.append(think)
            self.seen_keep_alive.append(keep_alive)
            if "Indonesian" in messages[0]["content"]:
                return {"message": {"content": "Halo Cylast, baik kok!", "tool_calls": []}}
            return {"message": {"content": "Doing great, Cylast.", "tool_calls": []}}

    cfg = LyraConfig(memory_file=tmp_path / "mem.txt")
    assert cfg.model == "qwen3.5:9b"
    assert cfg.think is False
    client = AwareClient()
    executor = ToolExecutor(memory_file=cfg.memory_file, confirm_fn=lambda n, a: True)
    agent = LyraAgent(config=cfg, executor=executor, client=client)

    _, l1 = agent.chat("Halo Lyra, apa kabar?")
    _, l2 = agent.chat("Hey Lyra, how are you doing today?")

    assert l1 == "id"
    assert l2 == "en"
    assert "strictly in natural Indonesian" in client.seen_system[0]
    assert "strictly in natural English" in client.seen_system[1]
    assert client.seen_think == [False, False]
    assert client.seen_keep_alive == ["30m", "30m"]


def test_agent_streams_thinking_chunks_and_records_thought(tmp_path: Path) -> None:
    class StreamingClient:
        def chat(
            self,
            model: str,
            messages: list[dict],
            tools: list[dict],
            think: bool = False,
            keep_alive: str = "30m",
            stream: bool = False,
        ):
            del model, messages, tools, think, keep_alive
            assert stream is True
            return iter(
                [
                    {"message": {"thinking": "First, check ", "content": ""}},
                    {"message": {"thinking": "what Cylast needs.", "content": ""}},
                    {"message": {"content": "Hi Cylast!"}, "eval_count": 12},
                ]
            )

    cfg = LyraConfig(memory_file=tmp_path / "mem.txt", think=True)
    executor = ToolExecutor(memory_file=cfg.memory_file, confirm_fn=lambda n, a: True)
    agent = LyraAgent(config=cfg, executor=executor, client=StreamingClient())

    chunks: list[str] = []
    reply, lang = agent.chat("Hey Lyra", on_thinking=chunks.append)

    assert reply == "Hi Cylast!"
    assert lang == "en"
    assert chunks == ["First, check ", "what Cylast needs."]
    assert agent.last_stats["thought"] == "First, check what Cylast needs."
    assert agent.last_stats["tokens"] == 12


def test_agent_omits_tools_for_plain_chat_and_passes_options(tmp_path: Path) -> None:
    seen_kwargs: list[dict] = []

    class FlexibleClient:
        def chat(self, model: str, messages: list[dict], tools=None, think=False, keep_alive="", options=None):
            seen_kwargs.append({"tools": tools, "options": options, "system": messages[0]["content"]})
            return {"message": {"content": "Hi!", "tool_calls": []}}

    cfg = LyraConfig(memory_file=tmp_path / "mem.txt")
    executor = ToolExecutor(memory_file=cfg.memory_file, confirm_fn=lambda n, a: True)
    agent = LyraAgent(config=cfg, executor=executor, client=FlexibleClient())

    agent.chat("hello")
    agent.chat("summarize this safari page")

    assert seen_kwargs[0]["tools"] is None
    assert seen_kwargs[0]["options"] == {"num_ctx": 4096, "num_predict": 180}
    assert [t["function"]["name"] for t in seen_kwargs[1]["tools"]] == ["safari_control"]
    assert seen_kwargs[1]["options"] == {"num_ctx": 4096, "num_predict": 420}


def test_agent_fast_router_skips_llm_for_direct_commands(tmp_path: Path) -> None:
    called_llm = []

    class FailIfCalledClient:
        def chat(self, *args, **kwargs):
            called_llm.append((args, kwargs))
            raise AssertionError("LLM should not be called for fast-routed command")

    cfg = LyraConfig(memory_file=tmp_path / "mem.txt")
    executor = ToolExecutor(memory_file=cfg.memory_file, confirm_fn=lambda n, a: True)
    agent = LyraAgent(config=cfg, executor=executor, client=FailIfCalledClient())

    events: list[tuple[str, dict, str]] = []
    from unittest.mock import patch

    with patch("lyra.macos_tools.run_osascript", return_value=(True, "50")):
        reply, _ = agent.chat(
            "turn volume to 50",
            on_tool_event=lambda n, a, r: events.append((n, a, r)),
        )

    assert called_llm == []
    assert reply == "Set volume to 50%."
    assert events[0][0] == "desktop_control"
    assert events[0][1] == {"action": "volume", "value": "50"}
