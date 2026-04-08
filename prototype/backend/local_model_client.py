"""
local_model_client.py — Drop-in replacement for the Anthropic client.

Routes all AI calls to the locally hosted fine-tuned clash-royale-coach model
via the LiteLLM proxy (OpenAI-compatible endpoint on fluffy:4002).

Usage in main.py:
    import os
    if os.environ.get("USE_LOCAL_MODEL") == "true":
        from local_model_client import LocalModelClient
        client = LocalModelClient()
    else:
        import anthropic
        client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

The LocalModelClient matches the subset of the Anthropic API used in main.py:
    client.messages.create(...)   — battle analysis, deck analysis, meta analysis
    client.messages.stream(...)   — coaching chat (streaming)

Card data is NEVER recalled from model weights — always injected as context.
Load cards.json at startup and pass relevant cards into each prompt.
"""

import os
import json
import asyncio
from pathlib import Path
from typing import AsyncGenerator, Any
from dataclasses import dataclass, field
from contextlib import contextmanager

from openai import OpenAI, AsyncOpenAI

# ─── Config ───────────────────────────────────────────────────────────────────

BASE_URL  = os.environ.get("LOCAL_MODEL_BASE_URL", "http://fluffy:4002/v1")
API_KEY   = os.environ.get("LOCAL_MODEL_API_KEY",  "ollama-local")
MODEL     = os.environ.get("LOCAL_MODEL_NAME",     "clash-royale-coach")
CARD_DB   = Path(os.environ.get("CARD_DB_PATH",    "/data/knowledge/cards.json"))

# ─── Card database (loaded once at startup) ───────────────────────────────────

def load_card_db() -> dict[str, dict]:
    """Load the live card database. Returns dict keyed by lowercase card name."""
    if not CARD_DB.exists():
        return {}
    cards = json.loads(CARD_DB.read_text())
    return {c["name"].lower(): c for c in cards}

CARD_DB_MAP: dict[str, dict] = {}  # populated on first use

def get_card_db() -> dict[str, dict]:
    global CARD_DB_MAP
    if not CARD_DB_MAP:
        CARD_DB_MAP = load_card_db()
    return CARD_DB_MAP

def cards_for_decks(*deck_lists: list[str]) -> str:
    """
    Return a JSON string of card facts for all cards in the given decks.
    Only factual data: name, elixir, type, rarity. NO strategic conclusions.
    The model reasons about strategy — not this function.
    """
    db = get_card_db()
    all_cards = [card for deck in deck_lists for card in deck]
    facts = []
    missing = []

    for card_name in all_cards:
        data = db.get(card_name.lower())
        if data:
            facts.append({
                "name":   data["name"],
                "elixir": data["elixir"],
                "type":   data.get("type"),
                "rarity": data.get("rarity"),
            })
        else:
            missing.append(card_name)

    result = json.dumps(facts, indent=2)
    if missing:
        result += f"\n\n// Cards not found in DB (may be newly released): {missing}"
    return result


# ─── Response shims (match Anthropic SDK response shape used in main.py) ─────

@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

@dataclass
class TextBlock:
    type: str = "text"
    text: str = ""

@dataclass
class ToolUseBlock:
    type: str = "tool_use"
    name: str = ""
    input: dict = field(default_factory=dict)

@dataclass
class MessageResponse:
    content: list
    model: str
    usage: Usage
    stop_reason: str = "end_turn"

class StreamContext:
    """Mimics the Anthropic stream context manager for streaming responses."""

    def __init__(self, chunks):
        self._chunks = chunks
        self._text = ""
        self._final: MessageResponse | None = None
        self._input_tokens = 0
        self._output_tokens = 0

    @property
    def text_stream(self):
        for chunk in self._chunks:
            delta = chunk.choices[0].delta if chunk.choices else None
            if delta and delta.content:
                self._text += delta.content
                self._output_tokens += 1  # approximate
                yield delta.content
            # capture usage if provided
            if hasattr(chunk, "usage") and chunk.usage:
                self._input_tokens = getattr(chunk.usage, "prompt_tokens", 0)
                self._output_tokens = getattr(chunk.usage, "completion_tokens", 0)

    def get_final_message(self) -> MessageResponse:
        return MessageResponse(
            content=[TextBlock(text=self._text)],
            model=MODEL,
            usage=Usage(
                input_tokens=self._input_tokens,
                output_tokens=self._output_tokens,
            ),
        )


# ─── Core system prompt (CR guardrail rules prepended to every call) ──────────

GUARDRAIL_PREFIX = """STRICT CARD DATA RULES:
- You will receive a CARD_DATABASE section with current card stats.
- ONLY reference card stats (elixir, HP, damage, abilities) from CARD_DATABASE.
- NEVER state card stats from memory.
- If a card is not in CARD_DATABASE, say: "I don't have current data for [card] — it may be newly released."
- Begin any stat citation with "According to current card data..."

REASONING REQUIREMENT:
- Always reason through situations step by step in <think> tags before advising.
- In <think>: identify archetypes, assess elixir, enumerate counter options, determine timing.
- After </think>: give clear, actionable advice.

"""


# ─── Messages namespace (matches anthropic.Anthropic().messages interface) ────

class Messages:
    def __init__(self, sync_client: OpenAI, async_client: AsyncOpenAI):
        self._sync  = sync_client
        self._async = async_client

    def create(
        self,
        model: str = MODEL,
        max_tokens: int = 1024,
        system: str = "",
        messages: list[dict] = None,
        tools: list[dict] = None,
        tool_choice: dict = None,
        thinking: dict = None,   # ignored — model always reasons via <think>
        **kwargs,
    ) -> MessageResponse:
        """
        Synchronous message creation. Replaces anthropic client.messages.create().

        Tool use: When tools are provided (e.g., generate_coaching_report),
        we instruct the model to return a JSON object matching the tool's
        input_schema directly. We parse it and return a ToolUseBlock.
        """
        full_system = GUARDRAIL_PREFIX + (system or "")
        oai_messages = [{"role": "system", "content": full_system}] + (messages or [])

        if tools and tool_choice:
            # JSON-mode structured output — tell the model to return the schema directly
            tool = next((t for t in tools if t["name"] == tool_choice.get("name")), tools[0])
            schema_str = json.dumps(tool["input_schema"], indent=2)
            oai_messages.append({
                "role": "user",
                "content": (
                    f"\nRespond with a valid JSON object matching this schema exactly. "
                    f"No markdown, no explanation — just the JSON:\n{schema_str}"
                )
            })

            response = self._sync.chat.completions.create(
                model=MODEL,
                max_tokens=max_tokens,
                messages=oai_messages,
                response_format={"type": "json_object"},
            )

            raw = response.choices[0].message.content or "{}"
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                # Best-effort extraction if model added prose
                import re
                match = re.search(r"\{.*\}", raw, re.DOTALL)
                parsed = json.loads(match.group()) if match else {}

            return MessageResponse(
                content=[ToolUseBlock(name=tool["name"], input=parsed)],
                model=MODEL,
                usage=Usage(
                    input_tokens=response.usage.prompt_tokens,
                    output_tokens=response.usage.completion_tokens,
                ),
            )

        # Standard text completion
        response = self._sync.chat.completions.create(
            model=MODEL,
            max_tokens=max_tokens,
            messages=oai_messages,
        )

        text = response.choices[0].message.content or ""
        return MessageResponse(
            content=[TextBlock(text=text)],
            model=MODEL,
            usage=Usage(
                input_tokens=response.usage.prompt_tokens,
                output_tokens=response.usage.completion_tokens,
            ),
        )

    @contextmanager
    def stream(
        self,
        model: str = MODEL,
        max_tokens: int = 800,
        system: str = "",
        messages: list[dict] = None,
        **kwargs,
    ):
        """
        Streaming context manager. Replaces:
            with client.messages.stream(...) as stream:
                for text in stream.text_stream: ...
                final = stream.get_final_message()
        """
        full_system = GUARDRAIL_PREFIX + (system or "")
        oai_messages = [{"role": "system", "content": full_system}] + (messages or [])

        chunks = self._sync.chat.completions.create(
            model=MODEL,
            max_tokens=max_tokens,
            messages=oai_messages,
            stream=True,
        )

        ctx = StreamContext(chunks)
        yield ctx


# ─── Public client class ──────────────────────────────────────────────────────

class LocalModelClient:
    """
    Drop-in replacement for anthropic.Anthropic().
    Points to the local fine-tuned model via LiteLLM proxy.

    Replace:
        client = anthropic.Anthropic(api_key=...)
    With:
        client = LocalModelClient()

    No other changes needed in main.py.
    """

    def __init__(self):
        self._sync  = OpenAI(base_url=BASE_URL, api_key=API_KEY)
        self._async = AsyncOpenAI(base_url=BASE_URL, api_key=API_KEY)
        self.messages = Messages(self._sync, self._async)

    @staticmethod
    def inject_card_data(prompt: str, *deck_lists: list[str]) -> str:
        """
        Prepend CARD_DATABASE section to a prompt for the given decks.
        Call this before passing prompt content to client.messages.create().

        Example:
            context = LocalModelClient.inject_card_data(
                battle_context,
                battle.player_deck,
                battle.opponent_deck,
            )
        """
        card_data = cards_for_decks(*deck_lists)
        return f"CARD_DATABASE (current as of today):\n{card_data}\n\n{prompt}"
