"""AI photo analysis (FR-04, FR-05, FR-06, FR-17, FR-21).

Order of use:
  1. Google Gemini (free tier) - set GEMINI_API_KEY. Returns is_leak, type, severity, confidence, description.
  2. Local CLIP model (optional fallback) - only if `transformers` and `torch` are installed
     (pip install -r requirements-ai.txt). Gives leak / not-leak and type; it cannot write descriptions.
  3. No AI available -> returns None and the report goes to "Needs manual review".
Results are cached by photo fingerprint, so the same photo is never sent twice.
"""
import base64
import hashlib
import json
import os
import urllib.error
import urllib.request

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
LEAK_TYPES = ("burst pipe", "small leak", "overflow", "stagnant water")
MIN_CONFIDENCE = 0.6
_cache = {}

ANALYSE_PROMPT = (
    "You check photos sent to a Sri Lankan water-leak reporting app. Does this photo show a water leak "
    "from a pipe or the public water network? Rain puddles, drains, rivers and the sea are NOT leaks. "
    'Reply ONLY with JSON: {"is_leak": true/false, "type": "burst pipe|small leak|overflow|stagnant water", '
    '"severity": 0-100, "confidence": 0-1, "description": "one short English sentence"}')

AFTER_PROMPT = (
    "This photo was taken after a water leak repair. Is water still leaking? "
    'Reply ONLY with JSON: {"still_leaking": true/false, "confidence": 0-1}')


def _gemini(prompt, image_bytes):
    if not GEMINI_KEY:
        return None
    body = {"contents": [{"parts": [{"text": prompt}, {"inline_data": {
        "mime_type": "image/jpeg", "data": base64.b64encode(image_bytes).decode()}}]}],
        "generationConfig": {"responseMimeType": "application/json"}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    try:
        req = urllib.request.Request(url, json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "x-goog-api-key": GEMINI_KEY})
        data = json.load(urllib.request.urlopen(req, timeout=25))
        return json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
    except urllib.error.HTTPError as e:
        # show Google's reason in the server window (the key itself is never printed)
        print(f"[Gemini error] model={GEMINI_MODEL} HTTP {e.code}: {e.read().decode(errors='ignore')[:400]}")
        return None  # graceful degradation -> manual review
    except Exception as e:
        print(f"[Gemini error] model={GEMINI_MODEL}: {type(e).__name__}: {e}")
        return None


# ---------- optional local fallback: CLIP ----------
_clip = None
CLIP_LABELS = {
    "a photo of a burst water pipe spraying water": ("burst pipe", True),
    "a photo of water leaking from a pipe onto a road": ("small leak", True),
    "a photo of an overflowing water tank or manhole": ("overflow", True),
    "a photo of stagnant water from a leaking pipe": ("stagnant water", True),
    "a photo of a rain puddle": (None, False),
    "a photo of a drain or canal": (None, False),
    "a photo of a river, lake or the sea": (None, False),
    "a photo of a normal dry street": (None, False),
}
SEVERITY_BY_TYPE = {"burst pipe": 85, "overflow": 60, "small leak": 35, "stagnant water": 30}


def _clip_analyse(image_bytes):
    global _clip
    try:
        if _clip is None:
            from transformers import pipeline  # optional dependency
            _clip = pipeline("zero-shot-image-classification", model="openai/clip-vit-base-patch32")
        import io
        from PIL import Image
        results = _clip(Image.open(io.BytesIO(image_bytes)), candidate_labels=list(CLIP_LABELS))
    except Exception:
        return None
    # Add up the scores of all "leak" labels and remember the best leak label
    leak_score = 0.0
    best_leak = None
    for r in results:
        leak_type_for_label, is_leak_label = CLIP_LABELS[r["label"]]
        if is_leak_label:
            leak_score += r["score"]
            if best_leak is None or r["score"] > best_leak["score"]:
                best_leak = r
    leak_type = CLIP_LABELS[best_leak["label"]][0]
    is_leak = leak_score >= 0.5
    return {"is_leak": is_leak, "type": leak_type, "severity": SEVERITY_BY_TYPE[leak_type],
            "confidence": round(leak_score if is_leak else 1 - leak_score, 2), "description": ""}


# ---------- public functions ----------
def analyse_photo(image_bytes):
    """Returns a dict with is_leak, type, severity, confidence, description, source - or None."""
    key = hashlib.sha256(image_bytes).hexdigest()
    if key in _cache:
        return _cache[key]
    result, source = _gemini(ANALYSE_PROMPT, image_bytes), "gemini"
    if result is None:
        result, source = _clip_analyse(image_bytes), "clip"
    if result is not None:
        result = clean(result)
        result["source"] = source
        _cache[key] = result  # only good answers are cached, so a failed call is tried again next time
    return result


def clean(r):
    """Make sure the AI answer has safe values."""
    leak_type = r.get("type") if r.get("type") in LEAK_TYPES else "small leak"
    return {"is_leak": bool(r.get("is_leak", False)), "type": leak_type,
            "severity": max(0, min(100, int(r.get("severity", 40) or 0))),
            "confidence": max(0.0, min(1.0, float(r.get("confidence", 0) or 0))),
            "description": str(r.get("description", ""))[:300]}


def is_trusted(result):
    return result is not None and result["is_leak"] and result["confidence"] >= MIN_CONFIDENCE


def check_after_photo(image_bytes):
    """Repair verification: {"still_leaking": bool, "confidence": float} or None if no AI."""
    r = _gemini(AFTER_PROMPT, image_bytes)
    if r is None:
        c = _clip_analyse(image_bytes)
        if c is None:
            return None
        return {"still_leaking": c["is_leak"], "confidence": c["confidence"]}
    return {"still_leaking": bool(r.get("still_leaking")), "confidence": float(r.get("confidence", 0) or 0)}


# ---------- repair verification: was the after-photo taken at the leak? ----------
SAME_PLACE_M = 100        # the after-photo's own GPS must be within 100 m of the leak
CREW_PHONE_NEAR_M = 200   # the crew's phone location is less exact, so we allow more


def distance_text(metres):
    """123 -> "123 m", 151730 -> "151.7 km" """
    return f"{metres} m" if metres < 1000 else f"{metres / 1000:.1f} km"


def check_repair_location(leak_lat, leak_lon, photo_lat=None, photo_lon=None, phone_lat=None, phone_lon=None):
    """Compare the leak's location with where the after-photo was taken.

    photo_lat / photo_lon : GPS saved inside the photo (EXIF) - the best proof
    phone_lat / phone_lon : the crew phone's location when they pressed "Mark Resolved"
    Returns (ok, text). ok is False only when the photo's own GPS clearly shows another place.
    """
    from .duplicates import haversine_m   # imported here to keep this file's imports simple

    if photo_lat is not None and photo_lon is not None:
        gap = round(haversine_m(leak_lat, leak_lon, photo_lat, photo_lon))
        if gap > SAME_PLACE_M:
            return False, f"after-photo was taken {distance_text(gap)} away from the leak"
        return True, f"same place (photo GPS {gap} m from the leak)"

    if phone_lat is not None and phone_lon is not None:
        gap = round(haversine_m(leak_lat, leak_lon, phone_lat, phone_lon))
        if gap > CREW_PHONE_NEAR_M:
            return True, f"crew phone was {distance_text(gap)} away - officer to check the place"
        return True, f"crew phone {gap} m from the leak"

    return True, "place not checked (no GPS in the photo or phone)"
