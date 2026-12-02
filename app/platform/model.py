"""call_model(): the single entry point for model calls.

Before a call: the task must be registered, the provider must be approved for
the task's data class, any image is re-encoded without metadata, and the call must fit the daily and monthly limits on
calls and cost, counted at its worst case. After it: output is validated
against the task's schema, and usage is recorded. Logs hold token counts and
cost only, never prompts or outputs.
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


TASKS = {
    "body.meal_estimate": Task(DataClass.PERSONAL, max_output_tokens=1024),
    "body.meal_photo_estimate": Task(DataClass.PERSONAL, max_output_tokens=1024),
    "growth.next_steps": Task(DataClass.PERSONAL, max_output_tokens=1024),
    "skin.summary": Task(DataClass.PERSONAL, max_output_tokens=1024),
    "skin.routine_check": Task(DataClass.PERSONAL, max_output_tokens=1024),
    "skin.ingredient_explain": Task(DataClass.LOW, max_output_tokens=1024),  # only an ingredient name
}

# Approved processors: SELFMAX sends no Class C data to Gemini.
GEMINI_DATA_CLASSES = {DataClass.LOW, DataClass.PERSONAL}

# gemini-4-hydrogen prices; thinking tokens are billed as output.
INPUT_USD_PER_TOKEN = 1.50 / 1_000_000
OUTPUT_USD_PER_TOKEN = 7.50 / 1_000_000

IMAGE_WORST_TOKENS = 3000  # an image counted generously for the worst-case check

DAILY_CALLS, DAILY_USD = 40, 0.10
MONTHLY_CALLS, MONTHLY_USD = 600, 2.00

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
            http_options=types.HttpOptions(timeout=30_000, retry_options=types.HttpRetryOptions(attempts=2)),
        )
    return _client


def get_ledger() -> UsageLedger:
    return UsageLedger()


def call_model[T: BaseModel](task_name: str, system: str, prompt: str, schema: type[T], image: bytes | None = None) -> tuple[T, str]:
    """Run a registered task, optionally with one image. Returns the validated
    output and the model name to record with it. Raises ModelUnavailable, or
    images.InvalidImage for an image that cannot be read."""
    task = TASKS[task_name]
    if task.data_class not in GEMINI_DATA_CLASSES:
        raise ModelUnavailable("not_approved")
    if image is not None:
        image = images.clean_jpeg(image)
    client = get_client()
    if client is None:
        raise ModelUnavailable("not_configured")

    now = datetime.now(UTC)
    day, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
    ledger = get_ledger()
    daily, monthly = ledger.totals(day, month)
    # Worst case: a token per character of input, and every output token used.
    worst_input = len(system + prompt) + (IMAGE_WORST_TOKENS if image is not None else 0)
    worst_usd = worst_input * INPUT_USD_PER_TOKEN + task.max_output_tokens * OUTPUT_USD_PER_TOKEN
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
            model=config.GEMINI_MODEL,
            contents=[types.Part.from_bytes(data=image, mime_type="image/jpeg"), prompt] if image is not None else prompt,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_json_schema=schema.model_json_schema(),
                max_output_tokens=task.max_output_tokens,
                thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW),
            ),
        )
        usage = response.usage_metadata
        input_tokens = usage.prompt_token_count or 0
        output_tokens = (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
        cost_usd = input_tokens * INPUT_USD_PER_TOKEN + output_tokens * OUTPUT_USD_PER_TOKEN
        logger.info(
            "model task=%s model=%s input_tokens=%d output_tokens=%d cost_usd=%.5f",
            task_name, config.GEMINI_MODEL, input_tokens, output_tokens, cost_usd,
        )
        return schema.model_validate_json(response.text or ""), config.GEMINI_MODEL
    except ValidationError:
        logger.warning("model task=%s returned invalid output", task_name)
        raise ModelUnavailable("invalid_output")
    except Exception as error:
        logger.warning("model task=%s failed: %s", task_name, type(error).__name__)
        raise ModelUnavailable("failed")
    finally:
        ledger.record(day, month, cost_usd)
