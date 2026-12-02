"""Filling in a product's key ingredients: from its name (Gemini with Google Search)
or from a photo of its packaging (Gemini reading the label).

Either way the result is a draft the user checks and edits before saving; nothing
is stored here. A lookup sends only the product's name and brand (then the
model's own notes, to structure them). A photo should
show the packaging, never skin; it is re-encoded without metadata and not stored.
"""

from pydantic import Field

from app.platform import model
from app.platform.schemas import StrictModel

MAX_PHOTO_BASE64 = 14_000_000  # about 10 MB of image, as for meal photos

KEY_INGREDIENTS = (
    "List only the key active ingredients that matter when building a routine, with their strength when the "
    "product states it, e.g. 'Retinol 0.3%', 'Salicylic acid 2%', 'Niacinamide 10%', 'Glycolic acid', "
    "'Vitamin C (ascorbic acid) 15%', 'Benzoyl peroxide 2.5%', 'Azelaic acid', 'Hyaluronic acid', 'Ceramides', "
    "'Tranexamic acid'. For sunscreens give the SPF, e.g. 'Sunscreen SPF 50'. Leave out water, bases, "
    "fragrance, preservatives, and thickeners. At most 10, most important first, each under 60 characters."
)

SEARCH_PROMPT = (
    "Always search Google for the exact skincare product first, preferring the brand's own site and large "
    "retailers. Then give its full name and brand as sold, and list its key active ingredients, one per line, "
    "with strengths when stated. Say plainly if you cannot find the exact product."
)

NOTES_PROMPT = (
    "You turn research notes about one skincare product into its name, brand, and key ingredients. "
    + KEY_INGREDIENTS
    + " Use only what the notes say. If the notes did not find the exact product asked for, set found to false "
    "and leave the lists empty."
)

PHOTO_PROMPT = (
    "You read a photo of a skincare product's packaging or ingredient list. Give the product name and brand as "
    "printed. " + KEY_INGREDIENTS + " Use only what is legible in the photo. If the photo does not show a "
    "skincare product, set found to false and leave the fields empty."
)


class ProductDraft(StrictModel):
    """What the model returns, and what the dashboard shows for checking."""

    found: bool
    name: str = Field(default="", max_length=80)
    brand: str = Field(default="", max_length=60)
    ingredients: list[str] = Field(default_factory=list, max_length=20)


class LookupResult(StrictModel):
    draft: ProductDraft
    sources: list[str]  # sites the lookup's search used; empty for photos, or if the model answered without searching
    model: str


class NotFound(Exception):
    pass


def _cleaned(draft: ProductDraft) -> ProductDraft:
    ingredients = list(dict.fromkeys(i.strip() for i in draft.ingredients if i.strip() and len(i.strip()) <= 60))[:10]
    if not draft.found or not (draft.name.strip() or ingredients):
        raise NotFound
    return draft.model_copy(update={"name": draft.name.strip(), "brand": draft.brand.strip(), "ingredients": ingredients})


def look_up(name: str, brand: str | None) -> LookupResult:
    """Two calls: a search for the product, then its notes structured. Raises NotFound or model.ModelUnavailable."""
    asked = f"Product: {name}" + (f"\nBrand: {brand}" if brand else "")
    notes, model_name, sources = model.search_text("skin.product_lookup", SEARCH_PROMPT, asked)
    draft, _ = model.call_model("skin.product_notes", NOTES_PROMPT, f"Asked for:\n{asked}\n\nNotes:\n{notes}", ProductDraft)
    return LookupResult(draft=_cleaned(draft), sources=sources[:5], model=model_name)


def read_photo(image: bytes) -> LookupResult:
    """Raises NotFound, model.ModelUnavailable, or images.InvalidImage."""
    draft, model_name = model.call_model("skin.product_photo", PHOTO_PROMPT, "Read this product's packaging.", ProductDraft, image=image)
    return LookupResult(draft=_cleaned(draft), sources=[], model=model_name)
