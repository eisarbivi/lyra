"""Lyra conversation and tool-calling agent powered by local Ollama."""

from __future__ import annotations

import inspect
import json
import re
import time
from typing import Any, Callable

from lyra.config import LyraConfig, build_system_prompt, load_memory
from lyra.fast_router import try_fast_action
from lyra.language import detect_language
from lyra.tools import ToolExecutor, select_tools_for_message

_THINK_TAG_RE = re.compile(r"<think>[\s\S]*?</think>\s*", re.IGNORECASE)
_THINK_CAPTURE_RE = re.compile(r"<think>([\s\S]*?)</think>", re.IGNORECASE)


def _needs_llm_synthesis(fn_name: str, fn_args: dict[str, Any], result: str) -> bool:
    """Return True only when a tool returns content Lyra should analyze/summarize."""
    if result.startswith(("Error:", "Cancelled:")):
        return False
    if fn_name in ("read_file", "delegate_to_antigravity"):
        return True
    if fn_name == "safari_control" and str(fn_args.get("action", "read_active")).lower() == "read_active":
        return True
    if fn_name == "desktop_control" and str(fn_args.get("action", "")).lower() == "clipboard_read":
        return True
    return False


def _get_field(obj: Any, key: str, default: Any = None) -> Any:
    """Safely read an attribute or dict key from SDK responses."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _parse_tool_arguments(raw_args: Any) -> dict[str, Any]:
    """Normalize tool call arguments whether provided as dict or JSON string."""
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str) and raw_args.strip():
        try:
            parsed = json.loads(raw_args)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return {}
    return {}


class LyraAgent:
    """Manages multi-turn bilingual conversation and macOS tool execution."""

    def __init__(
        self,
        config: LyraConfig,
        executor: ToolExecutor,
        client: Any | None = None,
    ) -> None:
        self.config = config
        self.executor = executor
        self._client = client
        self.history: list[dict[str, Any]] = []
        self.last_stats: dict[str, Any] = {
            "elapsed_s": 0.0,
            "step_elapsed_s": 0.0,
            "tokens": 0,
            "thought": "",
        }

    def _get_client(self) -> Any:
        if self._client is None:
            import ollama

            self._client = ollama.Client(host=self.config.ollama_host)
        return self._client

    def reset(self) -> None:
        """Clear conversation history."""
        self.history.clear()

    def _trimmed_history(self) -> list[dict[str, Any]]:
        limit = self.config.max_history_messages
        if len(self.history) <= limit:
            return list(self.history)
        sliced = list(self.history[-limit:])
        while sliced and sliced[0].get("role") != "user":
            sliced.pop(0)
        return sliced

    def chat(
        self,
        user_text: str,
        input_lang: str | None = None,
        on_tool_event: Callable[[str, dict[str, Any], str], None] | None = None,
        on_thinking: Callable[[str], None] | None = None,
        on_step_thought: Callable[[float, str], None] | None = None,
    ) -> tuple[str, str]:
        """Process a user turn, execute any requested tools, and return (reply, lang)."""
        if self.config.language in ("en", "id"):
            turn_lang = self.config.language
        else:
            turn_lang = detect_language(user_text, fallback=input_lang or "en")

        self.history.append({"role": "user", "content": user_text})
        self.history = self._trimmed_history()

        t0 = time.monotonic()
        fast_match = try_fast_action(user_text)
        if fast_match is not None:
            fn_name, fn_args = fast_match
            result = self.executor.execute(fn_name, fn_args)
            if on_tool_event is not None:
                on_tool_event(fn_name, fn_args, result)
            self.history.append({"role": "assistant", "content": result})
            elapsed = round(time.monotonic() - t0, 2)
            self.last_stats = {
                "elapsed_s": elapsed,
                "step_elapsed_s": elapsed,
                "tokens": 0,
                "thought": "",
            }
            return result, turn_lang

        client = self._get_client()
        total_tokens = 0
        last_thought = ""
        selected_tools = select_tools_for_message(user_text)

        for step_idx in range(self.config.max_tool_steps):
            step_t0 = time.monotonic()
            active_tools = selected_tools if step_idx == 0 else []
            memory_text = load_memory(self.config.memory_file)
            system_msg = {
                "role": "system",
                "content": build_system_prompt(
                    memory_text,
                    turn_lang,
                    include_tools=bool(active_tools),
                ),
            }
            messages = [system_msg, *self.history]

            chat_kwargs: dict[str, Any] = {
                "model": self.config.model,
                "messages": messages,
            }
            supports_stream = False
            try:
                params = inspect.signature(client.chat).parameters
                has_var_kw = any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
                )
                tools_param = params.get("tools")
                tools_required = (
                    tools_param is not None
                    and tools_param.default is inspect.Parameter.empty
                )
                if active_tools or tools_required:
                    chat_kwargs["tools"] = active_tools
                if "think" in params or has_var_kw:
                    chat_kwargs["think"] = self.config.think
                if "keep_alive" in params or has_var_kw:
                    chat_kwargs["keep_alive"] = "30m"
                if "options" in params or has_var_kw:
                    chat_kwargs["options"] = {
                        "num_ctx": 4096,
                        "num_predict": 420 if (self.config.think or step_idx > 0 or active_tools) else 180,
                    }
                supports_stream = ("stream" in params or has_var_kw) and on_thinking is not None
            except (TypeError, ValueError):
                if active_tools:
                    chat_kwargs["tools"] = active_tools

            if supports_stream:
                chat_kwargs["stream"] = True

            raw_content = ""
            step_thinking_parts: list[str] = []
            tool_calls: list[Any] = []
            try:
                if supports_stream:
                    stream_resp = client.chat(**chat_kwargs)
                    content_parts: list[str] = []
                    for chunk in stream_resp:
                        chunk_eval = _get_field(chunk, "eval_count", 0)
                        if chunk_eval:
                            total_tokens += int(chunk_eval or 0)
                        msg = _get_field(chunk, "message", {}) or {}
                        think_chunk = str(_get_field(msg, "thinking", "") or "")
                        if think_chunk:
                            step_thinking_parts.append(think_chunk)
                            if on_thinking is not None:
                                on_thinking(think_chunk)
                        content_chunk = str(_get_field(msg, "content", "") or "")
                        if content_chunk:
                            content_parts.append(content_chunk)
                        chunk_tools = _get_field(msg, "tool_calls", None)
                        if chunk_tools:
                            tool_calls.extend(chunk_tools)
                    raw_content = "".join(content_parts)
                else:
                    response = client.chat(**chat_kwargs)
                    total_tokens += int(_get_field(response, "eval_count", 0) or 0)
                    message = _get_field(response, "message", {})
                    raw_content = str(_get_field(message, "content", "") or "")
                    inline_thinking = str(_get_field(message, "thinking", "") or "")
                    if inline_thinking:
                        step_thinking_parts.append(inline_thinking)
                    tool_calls = _get_field(message, "tool_calls", None) or []
            except Exception as exc:
                elapsed = round(time.monotonic() - t0, 2)
                self.last_stats = {
                    "elapsed_s": elapsed,
                    "step_elapsed_s": elapsed,
                    "tokens": total_tokens,
                    "thought": last_thought,
                }
                err = self._format_ollama_error(exc)
                return err, turn_lang

            if not step_thinking_parts:
                captured = [m.strip() for m in _THINK_CAPTURE_RE.findall(raw_content) if m.strip()]
                if captured:
                    step_thinking_parts.extend(captured)

            step_thought = "".join(step_thinking_parts).strip()
            if step_thought:
                last_thought = step_thought

            step_elapsed = round(time.monotonic() - step_t0, 2)
            content = _THINK_TAG_RE.sub("", raw_content).strip()

            if not tool_calls:
                reply = content or ("Beres!" if turn_lang == "id" else "All set!")
                self.history.append({"role": "assistant", "content": reply})
                reply_lang = (
                    self.config.language
                    if self.config.language in ("en", "id")
                    else detect_language(reply, fallback=turn_lang)
                )
                self.last_stats = {
                    "elapsed_s": round(time.monotonic() - t0, 2),
                    "step_elapsed_s": step_elapsed,
                    "tokens": total_tokens,
                    "thought": step_thought or last_thought,
                }
                return reply, reply_lang

            if on_step_thought is not None:
                on_step_thought(step_elapsed, step_thought)

            self.history.append(
                {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": tool_calls,
                }
            )

            tool_results: list[str] = []
            needs_followup = False
            for call in tool_calls:
                fn_obj = _get_field(call, "function", {})
                fn_name = str(_get_field(fn_obj, "name", "") or "")
                fn_args = _parse_tool_arguments(_get_field(fn_obj, "arguments", {}))
                result = self.executor.execute(fn_name, fn_args)

                if on_tool_event is not None:
                    on_tool_event(fn_name, fn_args, result)

                tool_results.append(result)
                if _needs_llm_synthesis(fn_name, fn_args, result):
                    needs_followup = True

                self.history.append(
                    {
                        "role": "tool",
                        "tool_name": fn_name,
                        "content": result,
                    }
                )

            if not needs_followup and tool_results:
                direct_reply = "\n".join(tool_results)
                self.history.append({"role": "assistant", "content": direct_reply})
                self.last_stats = {
                    "elapsed_s": round(time.monotonic() - t0, 2),
                    "step_elapsed_s": step_elapsed,
                    "tokens": total_tokens,
                    "thought": step_thought or last_thought,
                }
                return direct_reply, turn_lang

        limit_msg = (
            "Eh, kebanyakan langkah nih—coba kita pecah jadi tugas yang lebih simpel yuk."
            if turn_lang == "id"
            else "Whoa, that took too many tool steps in one go—let's break it into a smaller request."
        )
        self.history.append({"role": "assistant", "content": limit_msg})
        elapsed = round(time.monotonic() - t0, 2)
        self.last_stats = {
            "elapsed_s": elapsed,
            "step_elapsed_s": elapsed,
            "tokens": total_tokens,
            "thought": last_thought,
        }
        return limit_msg, turn_lang

    def _format_ollama_error(self, exc: Exception) -> str:
        text = str(exc)
        lowered = text.lower()
        if "connection" in lowered or "refused" in lowered or "connect" in lowered:
            return (
                f"Cannot reach Ollama at {self.config.ollama_host}. "
                "Start it with `ollama serve` (or run `./setup.sh`)."
            )
        if "not found" in lowered or "404" in lowered:
            return (
                f"Model '{self.config.model}' is not pulled in Ollama yet. "
                f"Run `ollama pull {self.config.model}`."
            )
        return f"Ollama error: {text}"
