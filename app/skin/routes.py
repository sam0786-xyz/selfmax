"""Skin API: products, morning and evening routines, and routine logs."""

import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Path

from app.platform import config
from app.platform.auth import require_access
from app.platform.schemas import Domain, Provenance
from app.skin import routines as skin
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


# --- Today and logs ---


@router.get("/today")
def skin_today(store: SkinStore = Depends(get_skin_store)) -> SkinToday:
    today = _today()
    products = {p.id: p for p in store.products()}
    routines = store.routines()
    logs = store.logs_since(today - timedelta(days=STREAK_WINDOW_DAYS))
    return SkinToday(
        date=today,
        morning=routine_today(RoutineName.MORNING, routines, products, logs, today),
        evening=routine_today(RoutineName.EVENING, routines, products, logs, today),
    )


def _log_date(logged_on: date) -> date:
    today = _today()
    if not today - timedelta(days=skin.BACKFILL_DAYS) <= logged_on <= today:
        raise HTTPException(status_code=422, detail=f"Routines can be logged for today or up to {skin.BACKFILL_DAYS} days back.")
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
