"""Skin API: products and their ingredients, morning and evening routines, ingredient conflicts, routine logs, and check-ins."""

import base64
import binascii
import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import Field

from app.platform import config, model
from app.platform.auth import require_access
from app.platform.images import InvalidImage
from app.platform.schemas import Domain, Provenance, StrictModel
from app.skin import conflicts as clashes
from app.skin import ingredients as guide
from app.skin import lookup
from app.skin import observations as checkins
from app.skin import routines as skin
from app.skin.conflicts import CheckDraft, Conflict
from app.skin.ingredients import Explanation, IngredientView, SavedExplanation
from app.skin.observations import Comparison, Observation, ObservationIn, SummaryDraft
from app.skin.routines import (
    LoggedProduct,
    Product,
    ProductIn,
    ProductPatch,
    ProductView,
    RoutineLog,
    RoutineLogIn,
    RoutineName,
    Routines,
    SkinToday,
    log_id,
    routine_today,
    usage,
)
from app.skin.store import SkinStore, get_skin_store

RECORD_ID = r"^[0-9a-f]{32}$"
STREAK_WINDOW_DAYS = 120  # logs read for streaks and usage
HISTORY_DAYS = 120  # check-ins (and logs) read for history, comparisons, and summaries

router = APIRouter(prefix="/v1/skin", dependencies=[Depends(require_access)])


def _today() -> date:
    return datetime.now(config.LOCAL_TZ).date()


def _record(**fields) -> dict:
    return {
        "domain": Domain.SKIN,
        "owner": config.OWNER,
        "schema_version": skin.SCHEMA_VERSION,
        "provenance": Provenance.USER_ENTERED,
        "created_at": datetime.now(UTC),
        **fields,
    }


def _product_or_404(store: SkinStore, product_id: str) -> Product:
    product = next((p for p in store.products() if p.id == product_id), None)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    return product


# --- Products ---


@router.get("/products")
def list_products(store: SkinStore = Depends(get_skin_store)) -> list[ProductView]:
    today = _today()
    used = usage(store.logs_since(today - timedelta(days=STREAK_WINDOW_DAYS)), today)
    views = [
        ProductView(**p.model_dump(), last_used_on=used.get(p.id, (None, 0))[0], uses_30d=used.get(p.id, (None, 0))[1])
        for p in store.products()
    ]
    return sorted(views, key=lambda p: (p.status != skin.ProductStatus.ACTIVE, p.name.lower()))


@router.post("/products", status_code=201)
def create_product(body: ProductIn, store: SkinStore = Depends(get_skin_store)) -> Product:
    brand = (body.brand or "").strip() or None
    product = Product(**_record(id=uuid.uuid4().hex, name=body.name.strip(), brand=brand, ingredients=body.ingredients))
    store.put_product(product)
    return product


class LookupIn(StrictModel):
    name: str = Field(min_length=2, max_length=80)
    brand: str | None = Field(default=None, max_length=60)


class PhotoIn(StrictModel):
    image_base64: str = Field(min_length=1, max_length=lookup.MAX_PHOTO_BASE64)


def _draft(run) -> lookup.LookupResult:
    try:
        return run()
    except lookup.NotFound:
        raise HTTPException(status_code=422, detail="Couldn't identify that product. Enter its key ingredients by hand.")
    except InvalidImage:
        raise HTTPException(status_code=422, detail="The photo could not be read.")
    except model.ModelUnavailable as error:
        if error.reason == "limit_reached":
            raise HTTPException(status_code=429, detail="Today's Gemini limit is reached. Enter the ingredients by hand.")
        raise HTTPException(status_code=503, detail="Gemini is unavailable right now. Enter the ingredients by hand.")


@router.post("/products/lookup")
def look_up_product(body: LookupIn) -> lookup.LookupResult:
    """Key ingredients for a product, from Gemini with Google Search. A draft: nothing is stored."""
    return _draft(lambda: lookup.look_up(body.name.strip(), (body.brand or "").strip() or None))


@router.post("/products/photo")
def read_product_photo(body: PhotoIn) -> lookup.LookupResult:
    """Name, brand, and key ingredients read from a photo of the packaging. A draft: the photo is not stored."""
    try:
        image = base64.b64decode(body.image_base64, validate=True)
    except binascii.Error:
        raise HTTPException(status_code=422, detail="The photo could not be read.")
    return _draft(lambda: lookup.read_photo(image))


@router.patch("/products/{product_id}")
def update_product(body: ProductPatch, product_id: str = Path(pattern=RECORD_ID), store: SkinStore = Depends(get_skin_store)) -> Product:
    product = _product_or_404(store, product_id)
    changes = {k: v for k, v in body.model_dump().items() if k in body.model_fields_set and (v is not None or k == "brand")}
    if "name" in changes:
        changes["name"] = changes["name"].strip()
    if "brand" in changes:
        changes["brand"] = (changes["brand"] or "").strip() or None
    product = product.model_copy(update=changes)
    store.put_product(product)
    return product


@router.delete("/products/{product_id}", status_code=204)
def delete_product(product_id: str = Path(pattern=RECORD_ID), store: SkinStore = Depends(get_skin_store)) -> None:
    """Also removes the product from both routines. Past logs keep its name."""
    _product_or_404(store, product_id)
    routines = store.routines()
    store.put_routines(
        Routines(
            morning=[s for s in routines.morning if s.product_id != product_id],
            evening=[s for s in routines.evening if s.product_id != product_id],
        )
    )
    store.delete_product(product_id)


# --- Ingredients ---


@router.get("/ingredients")
def list_ingredients(store: SkinStore = Depends(get_skin_store)) -> list[IngredientView]:
    """Each key ingredient of the active products, with its explanation if there is one."""
    return guide.ingredient_views(store.products(), store.explanations())


class ExplainIn(StrictModel):
    ingredient: str = Field(min_length=1, max_length=60)


@router.post("/ingredients/explain")
def explain_ingredient(body: ExplainIn, store: SkinStore = Depends(get_skin_store)) -> Explanation:
    """The guide's explanation, a saved one, or a new one from Gemini that is then saved."""
    key = guide.key(body.ingredient)
    listed = {guide.key(i): i for p in store.products() if p.status == skin.ProductStatus.ACTIVE for i in p.ingredients}
    if key not in listed:
        raise HTTPException(status_code=404, detail="That is not a key ingredient of one of your products.")
    ingredient = listed[key]  # as written in the product, not as sent
    found = guide.from_guide(ingredient)
    if found:
        return found
    saved = store.explanations()
    if key in saved:
        return saved[key].view()
    try:
        result, model_name = guide.explain(ingredient)
    except guide.NotRecognised:
        raise HTTPException(status_code=422, detail="Gemini did not recognise that ingredient. Check its spelling.")
    except model.ModelUnavailable as error:
        if error.reason == "limit_reached":
            raise HTTPException(status_code=429, detail="Today's explanation limit is reached. Try again tomorrow.")
        raise HTTPException(status_code=503, detail="Explanations are unavailable right now.")
    explanation = SavedExplanation(
        **_record(
            id=hashlib.sha256(key.encode()).hexdigest()[:32],
            provenance=Provenance.MODEL_ESTIMATED,
            model=model_name,
            key=key,
            name=guide.clean(ingredient),
            **result.model_dump(exclude={"recognised"}),
        )
    )
    store.put_explanation(explanation)
    return explanation.view()


# --- Routines ---


@router.get("/routines")
def get_routines(store: SkinStore = Depends(get_skin_store)) -> Routines:
    return store.routines()


@router.put("/routines")
def put_routines(body: Routines, store: SkinStore = Depends(get_skin_store)) -> Routines:
    known = {p.id for p in store.products()}
    if any(step.product_id not in known for step in body.morning + body.evening):
        raise HTTPException(status_code=422, detail="Every step must be one of your products.")
    store.put_routines(body)
    return body


@router.get("/conflicts")
def get_conflicts(store: SkinStore = Depends(get_skin_store)) -> list[Conflict]:
    """Possible ingredient conflicts in the saved routines, from fixed rules."""
    return clashes.find(store.routines(), store.products())


@router.post("/routines/check")
def check_routines(store: SkinStore = Depends(get_skin_store)) -> CheckDraft:
    """A Gemini check of the saved routines for conflicts the rules miss, on request. Not saved."""
    routines, products = store.routines(), store.products()
    if not any(skin.describe_routines(routines, products).values()):
        raise HTTPException(status_code=422, detail="Add products to your routines first.")
    try:
        return clashes.check(routines, products, clashes.find(routines, products))
    except model.ModelUnavailable as error:
        if error.reason == "limit_reached":
            raise HTTPException(status_code=429, detail="Today's check limit is reached. Try again tomorrow.")
        raise HTTPException(status_code=503, detail="The check is unavailable right now.")


# --- Today and logs ---


@router.get("/today")
def skin_today(on: date | None = None, store: SkinStore = Depends(get_skin_store)) -> SkinToday:
    """Today's routines, or an earlier day's (up to BACKFILL_DAYS back) to log one that was missed."""
    day = _log_date(on) if on else _today()
    products = {p.id: p for p in store.products()}
    routines = store.routines()
    logs = store.logs_since(day - timedelta(days=STREAK_WINDOW_DAYS))
    return SkinToday(
        date=day,
        morning=routine_today(RoutineName.MORNING, routines, products, logs, day),
        evening=routine_today(RoutineName.EVENING, routines, products, logs, day),
    )


def _log_date(logged_on: date) -> date:
    today = _today()
    if not today - timedelta(days=skin.BACKFILL_DAYS) <= logged_on <= today:
        raise HTTPException(status_code=422, detail=f"Pick today or a day up to {skin.BACKFILL_DAYS} days back.")
    return logged_on


@router.put("/logs/{logged_on}/{routine}")
def log_routine(logged_on: date, routine: RoutineName, body: RoutineLogIn, store: SkinStore = Depends(get_skin_store)) -> RoutineLog:
    """Logging the same routine on the same day again replaces the earlier log."""
    day = _log_date(logged_on)
    if set(body.used) & set(body.skipped):
        raise HTTPException(status_code=422, detail="A product is either used or skipped, not both.")
    products = {p.id: p for p in store.products()}
    if any(pid not in products for pid in body.used + body.skipped):
        raise HTTPException(status_code=422, detail="Every product must be one of your products.")

    def logged(ids: list[str]) -> list[LoggedProduct]:
        return [LoggedProduct(product_id=pid, name=products[pid].name) for pid in dict.fromkeys(ids)]

    log = RoutineLog(
        **_record(id=log_id(day, routine), logged_on=day, routine=routine, used=logged(body.used), skipped=logged(body.skipped))
    )
    store.put_log(log)
    return log


@router.delete("/logs/{logged_on}/{routine}", status_code=204)
def undo_log(logged_on: date, routine: RoutineName, store: SkinStore = Depends(get_skin_store)) -> None:
    if not store.delete_log(log_id(logged_on, routine)):
        raise HTTPException(status_code=404, detail="Nothing logged for that routine on that day.")


# --- Check-ins ---


@router.get("/observations")
def list_observations(store: SkinStore = Depends(get_skin_store)) -> list[Observation]:
    since = _today() - timedelta(days=HISTORY_DAYS)
    return sorted(store.observations_since(since), key=lambda o: o.observed_on, reverse=True)


@router.put("/observations/{observed_on}")
def check_in(observed_on: date, body: ObservationIn, store: SkinStore = Depends(get_skin_store)) -> Observation:
    """Checking in again on the same day replaces that day's check-in."""
    day = _log_date(observed_on)
    products = {p.id: p for p in store.products()}
    if any(pid not in products for pid in body.suspects):
        raise HTTPException(status_code=422, detail="Every suspected product must be one of your products.")
    observation = Observation(
        **_record(
            id=day.isoformat(),
            observed_on=day,
            overall=body.overall,
            concerns=body.concerns,
            note=(body.note or "").strip() or None,
            photos_taken=body.photos_taken,
            reaction=body.reaction,
            suspects=[LoggedProduct(product_id=pid, name=products[pid].name) for pid in dict.fromkeys(body.suspects)],
        )
    )
    store.put_observation(observation)
    return observation


@router.delete("/observations/{observed_on}", status_code=204)
def delete_observation(observed_on: date, store: SkinStore = Depends(get_skin_store)) -> None:
    if not store.delete_observation(observed_on.isoformat()):
        raise HTTPException(status_code=404, detail="No check-in on that day.")


def _history(store: SkinStore, today: date) -> tuple[list[Observation], list[RoutineLog], list[Product]]:
    since = today - timedelta(days=HISTORY_DAYS)
    return store.observations_since(since), store.logs_since(since), store.products()


@router.get("/progress")
def get_progress(store: SkinStore = Depends(get_skin_store)) -> list[Comparison]:
    today = _today()
    return checkins.progress(*_history(store, today), today)


@router.post("/summary")
def summary(store: SkinStore = Depends(get_skin_store)) -> SummaryDraft:
    """A Gemini summary of recent check-ins, on request. Not saved."""
    today = _today()
    observations, logs, products = _history(store, today)
    if len(observations) < checkins.MIN_CHECKINS:
        raise HTTPException(status_code=422, detail=f"Do at least {checkins.MIN_CHECKINS} check-ins first.")
    comparisons = checkins.progress(observations, logs, products, today)
    try:
        return checkins.summarise(observations, store.routines(), products, comparisons)
    except model.ModelUnavailable as error:
        if error.reason == "limit_reached":
            raise HTTPException(status_code=429, detail="Today's summary limit is reached. Try again tomorrow.")
        raise HTTPException(status_code=503, detail="Summaries are unavailable right now.")
