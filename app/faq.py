"""FAQ search: small, deterministic keyword ranking. No guessing: no keyword hit, no result."""
import math
import re

STOP = set("a an the is are was were be do does did i we you my me our your can could should would will how what when where which who why "
           "to of in on at for and or it its this that there any about with from if so please tell".split())
SYNONYMS = {"move": "reschedule", "postpone": "reschedule", "rebook": "reschedule",
            "fee": "payment", "fees": "payment", "cost": "payment", "price": "payment"}


def _stem(word: str) -> str:
    word = SYNONYMS.get(word, word)
    for suffix in ("ing", "ed", "es", "s", "e"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def tokens(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


def current_faqs(faqs: list[dict], role: str) -> list[dict]:
    """Drop internal-only entries for non-coaches, and drop entries superseded by a
    newer entry with the same question (the dataset has two reschedule and two refund policies)."""
    visible = [f for f in faqs if f.get("audience", "all") == "all" or role == "coach"]
    newest: dict[str, dict] = {}
    for f in visible:
        key = " ".join(f["question"].lower().split())
        if key not in newest or f["updated_at"] > newest[key]["updated_at"]:
            newest[key] = f
    return list(newest.values())


def search(faqs: list[dict], query: str, limit: int = 5) -> list[dict]:
    q = set(tokens(query))
    docs = [(f, set(tokens(f["question"])), set(tokens(f["answer"]))) for f in faqs]
    scored = []
    for f, qt, at in docs:
        score = 0.0
        for t in q:
            idf = math.log(1 + len(docs) / (1 + sum(t in a or t in b for _, a, b in docs)))
            score += idf * (3 if t in qt else 1 if t in at else 0)
        if score > 0:
            scored.append((score, f))
    scored.sort(key=lambda x: (-x[0], x[1]["faq_id"]))
    if not scored:
        return []
    top = scored[0][0]
    return [f for s, f in scored if s >= 0.35 * top][:limit]
