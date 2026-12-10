"""call_model(): the single entry point for model calls.

Before a call: the task must be registered, the provider must be approved for
the task's data class, any image is re-encoded without metadata, and the call must fit the daily and monthly limits on
calls and cost, counted at its worst case. After it: output is validated
against the task's schema, and usage is recorded. Logs hold token counts and
cost only, never prompts or outputs.

Tasks registered with search may use Google Search (search_text). The model
rarely searches when asked for structured output, so those calls return plain
text; turn it into structured data with a second, ordinary call_model task.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from google import genai
from google.cloud import firestore as fs
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.platform import config, firestore, images

logger = logging.getLogger("selfmax")


class DataClass(StrEnum):
    """The data classes in docs/ARCHITECTURE.md."""

    LOW = "A"
    PERSONAL = "B"
    HIGHLY_SENSITIVE = "C"


@dataclass(frozen=True)
class Task:
    data_class: DataClass
    max_output_tokens: int  # includes thinking tokens
    search: bool = False  # may use Google Search; only through search_text
    model: str | None = None  # None: config.GEMINI_MODEL


# Reading a plate from a photo is the hardest task, so it gets the stronger model.
PHOTO_MODEL = "gemini-4-neon"

# Meal tasks allow 2,048 tokens: a plate of many items with questions ran past 1,024 and was cut off.
TASKS = {
    "body.meal_estimate": Task(DataClass.PERSONAL, max_output_tokens=2048),
    "body.meal_photo_estimate": Task(DataClass.PERSONAL, max_output_tokens=2048, model=PHOTO_MODEL),
    "body.meal_recheck": Task(DataClass.PERSONAL, max_output_tokens=2048),  # a corrected meal draft as text, no photo
    "growth.next_steps": Task(DataClass.PERSONAL, max_output_tokens=1024),
    "skin.summary": Task(DataClass.PERSONAL, max_output_tokens=1024),
    "skin.routine_check": Task(DataClass.PERSONAL, max_output_tokens=1024),
    "skin.ingredient_explain": Task(DataClass.LOW, max_output_tokens=1024),  # only an ingredient name
    "skin.product_lookup": Task(DataClass.LOW, max_output_tokens=2048, search=True),  # only a product's name and brand
    "skin.product_notes": Task(DataClass.LOW, max_output_tokens=1024),  # the lookup's own notes, to structure
    "skin.product_photo": Task(DataClass.PERSONAL, max_output_tokens=1024),  # a photo of a product's packaging
}

# Approved processors: SELFMAX sends no Class C data to Gemini.
GEMINI_DATA_CLASSES = {DataClass.LOW, DataClass.PERSONAL}

# USD per input and output token; thinking tokens are billed as output. A model not listed is
# counted at the highest price listed, so the limits stay safe.
PRICES = {
    "gemini-4-hydrogen": (1.50 / 1_000_000, 7.50 / 1_000_000),
    "gemini-4-neon": (3.00 / 1_000_000, 15.00 / 1_000_000),
}


def prices(model_name: str) -> tuple[float, float]:
    return PRICES.get(model_name, max(PRICES.values()))


IMAGE_WORST_TOKENS = 3000  # an image counted generously for the worst-case check
SEARCH_USD_PER_QUERY = 14 / 1000  # Google Search grounding, counted at the paid rate (ignoring any free allowance)
SEARCH_WORST_QUERIES = 3

DAILY_CALLS, DAILY_USD = 40, 0.20
MONTHLY_CALLS, MONTHLY_USD = 600, 3.00

USAGE = "platform_model_usage"


class ModelUnavailable(Exception):
    def __init__(self, reason: str):  # not_configured, limit_reached, failed, invalid_output
        super().__init__(reason)
        self.reason = reason


@dataclass
class Usage:
    calls: int = 0
    cost_usd: float = 0.0


class UsageLedger:
    """Calls and cost per UTC day and month, in Firestore."""

    def totals(self, day: str, month: str) -> tuple[Usage, Usage]:
        docs = [firestore.client().collection(USAGE).document(key).get() for key in (day, month)]
        return tuple(Usage(**(doc.to_dict() or {})) if doc.exists else Usage() for doc in docs)

    def record(self, day: str, month: str, cost_usd: float) -> None:
        batch = firestore.client().batch()
        for key in (day, month):
            ref = firestore.client().collection(USAGE).document(key)
            batch.set(ref, {"calls": fs.Increment(1), "cost_usd": fs.Increment(cost_usd)}, merge=True)
        batch.commit()


_client: genai.Client | None = None


def get_client() -> genai.Client | None:
    global _client
    if _client is None and config.GEMINI_API_KEY:
        _client = genai.Client(
            api_key=config.GEMINI_API_KEY,
            http_options=types.HttpOptions(timeout=60_000, retry_options=types.HttpRetryOptions(attempts=2)),
        )
    return _client


def get_ledger() -> UsageLedger:
    return UsageLedger()


def call_model[T: BaseModel](task_name: str, system: str, prompt: str, schema: type[T], image: bytes | None = None) -> tuple[T, str]:
    """Run a registered task, optionally with one image. Returns the validated
    output and the model name to record with it. Raises ModelUnavailable, or
    images.InvalidImage for an image that cannot be read."""
    text, model_name, _ = _call(task_name, system, prompt, schema, image, search=False)
    try:
        return schema.model_validate_json(text), model_name
    except ValidationError:
        logger.warning("model task=%s returned invalid output", task_name)
        raise ModelUnavailable("invalid_output")


def search_text(task_name: str, system: str, prompt: str) -> tuple[str, str, list[str]]:
    """Run a search task: the model may use Google Search. Returns its plain-text
    answer, the model name, and the sites the answer was grounded on (names such
    as "example.com", not links; empty if it did not search). Raises ModelUnavailable."""
    if not TASKS[task_name].search:
        raise ModelUnavailable("not_approved")
    return _call(task_name, system, prompt, None, None, search=True)


def _call(
    task_name: str, system: str, prompt: str, schema: type[BaseModel] | None, image: bytes | None, search: bool
) -> tuple[str, str, list[str]]:
    task = TASKS[task_name]
    if task.data_class not in GEMINI_DATA_CLASSES:
        raise ModelUnavailable("not_approved")
    if image is not None:
        image = images.clean_jpeg(image)
    client = get_client()
    if client is None:
        raise ModelUnavailable("not_configured")
    model_name = task.model or config.GEMINI_MODEL
    input_usd, output_usd = prices(model_name)

    now = datetime.now(UTC)
    day, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
    ledger = get_ledger()
    daily, monthly = ledger.totals(day, month)
    # Worst case: a token per character of input, and every output token used.
    worst_input = len(system + prompt) + (IMAGE_WORST_TOKENS if image is not None else 0)
    worst_usd = worst_input * input_usd + task.max_output_tokens * output_usd
    if search:
        worst_usd += SEARCH_WORST_QUERIES * SEARCH_USD_PER_QUERY
    if (
        daily.calls >= DAILY_CALLS
        or monthly.calls >= MONTHLY_CALLS
        or daily.cost_usd + worst_usd > DAILY_USD
        or monthly.cost_usd + worst_usd > MONTHLY_USD
    ):
        logger.warning("model task=%s refused: limit reached", task_name)
        raise ModelUnavailable("limit_reached")

    cost_usd = 0.0
    try:
        response = client.models.generate_content(
            model=model_name,
            contents=[types.Part.from_bytes(data=image, mime_type="image/jpeg"), prompt] if image is not None else prompt,
            config=types.GenerateContentConfig(
                system_instruction=system,
                max_output_tokens=task.max_output_tokens,
                thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW),
                **({"tools": [types.Tool(google_search=types.GoogleSearch())]} if search else {}),
                **({"response_mime_type": "application/json", "response_json_schema": schema.model_json_schema()} if schema else {}),
            ),
        )
        usage = response.usage_metadata
        input_tokens = usage.prompt_token_count or 0
        output_tokens = (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
        grounding = response.candidates[0].grounding_metadata if search and response.candidates else None
        queries = len(grounding.web_search_queries or []) if grounding else 0
        cost_usd = input_tokens * input_usd + output_tokens * output_usd + queries * SEARCH_USD_PER_QUERY
        logger.info(
            "model task=%s model=%s input_tokens=%d output_tokens=%d search_queries=%d cost_usd=%.5f",
            task_name, model_name, input_tokens, output_tokens, queries, cost_usd,
        )
        sources = [c.web.title for c in (grounding.grounding_chunks or []) if c.web and c.web.title] if grounding else []
        return response.text or "", model_name, list(dict.fromkeys(sources))
    except Exception as error:
        logger.warning("model task=%s failed: %s", task_name, type(error).__name__)
        raise ModelUnavailable("failed")
    finally:
        ledger.record(day, month, cost_usd)
