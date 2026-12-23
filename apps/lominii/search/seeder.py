"""Boot-time multilingual seeding for LOMINII GSP Grid & Centralized MemoryGrid."""
from __future__ import annotations

import asyncio
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import httpx
from sqlalchemy import func, select, text

from lominii_platform.database import async_session, engine
from lominii_platform.gsp import normalise
from lominii_platform.ingest import index_into_memory_grid
from lominii_platform.models.crawler import CrawlerWebsiteToken
from lominii_platform.models.search import (
    Correction,
    DictionaryCache,
    DictionaryGridEntry,
    DictionaryLexicalToken,
    NewsArticle,
    Search,
)
from lominii_platform.alphabets import ALPHABETS, normalize_lang
from apps.lominii.search import router as search_router

DICT_API_LANGUAGES = {"en", "fr", "de", "es", "pt", "it", "ru", "ar", "hi", "ja", "ko", "tr"}
ALL_SUPPORTED_LANGS = [k for k in ALPHABETS.keys() if k != "default"]
DEFAULT_SEED_LANGS = "en,yo,ha,ig,sw,fr,de,es,ar"

MISS_DAYS = 7
LOCK_KEY = 7740011223
STATE = search_router.SEEDER_STATE

STARTER_WORDS: dict[str, list[str]] = {
    "en": "time person year way day thing man world life hand part child eye woman place work week case point government company number group problem fact water money story book word business night house family city school friend music light door road river food market garden window mother father sister brother teacher doctor farmer village country language dream season winter summer morning evening health power moment idea reason answer question change energy memory nature animal bird tree flower mountain ocean island bridge machine engine paper letter picture voice silence courage wisdom freedom justice peace honest".split(),
    "yo": "ọjọ́ omi ilé ọmọ ènìyàn ayé ọkùnrin obìnrin ọwọ́ orí ojú ọkàn iṣẹ́ ìlú orílẹ̀-èdè èdè ìwé ìmọ̀ òtítọ́ àlàáfíà ìfẹ́ agbára ìlera oúnjẹ ọjà ilé-ìwé olùkọ́ dókítà àgbẹ̀ ìdílé bàbá ìyá arákùnrin arábìnrin òjò oòrùn òṣùpá ìràwọ̀ igi odò òkun òkè ẹyẹ ẹranko".split(),
    "ha": "rana ruwa gida yaro mutum duniya namiji mace hannu kai ido zuciya aiki gari kasa harshe littafi ilimi gaskiya zaman-lafiya kauna karfi lafiya abinci kasuwa makaranta malami likita manomi iyali uba uwa dan-uwa yar-uwa ruwan-sama rana wata tauraro itace kogi".split(),
    "ig": "ụbọchị mmiri ụlọ nwa mmadụ ụwa nwoke nwanyị aka isi anya obi ọrụ obodo ala asụsụ akwụkwọ amamihe eziokwu udo ịhụnanya ike ahụike nri ahịa ụlọ-akwụkwọ onye-nkuzi dọkịta onye-ọrụ-ugbo ezinụlọ nna nne nwanne-nwoke nwanne-nwanyị mmiri-ozuzo anwụ ọnwa kpakpando osisi osimiri".split(),
    "sw": "siku maji nyumba mtoto mtu dunia mwanaume mwanamke mkono kichwa jicho moyo kazi mji nchi lugha kitabu elimu ukweli amani upendo nguvu afya chakula soko shule mwalimu daktari mkulima familia baba mama kaka dada mvua jua mwezi nyota mti mto bahari mlima".split(),
    "fr": "maison famille ami enfant homme femme jour nuit temps monde ville pays eau pain livre école travail amour vie main tête cœur porte route rivière jardin fenêtre mère père médecin village langue rêve saison hiver été matin soir santé idée raison réponse question changement nature animal oiseau arbre fleur montagne océan île pont machine papier liberté paix".split(),
    "de": "haus familie freund kind mann frau tag nacht zeit welt stadt land wasser brot buch schule arbeit liebe leben hand kopf herz auge tür straße fluss garten fenster mutter vater schwester bruder lehrer arzt dorf sprache traum jahreszeit winter sommer morgen abend gesundheit idee grund antwort frage natur tier vogel baum blume berg meer freiheit frieden".split(),
    "es": "tiempo persona año día mundo vida mano parte niño ojo mujer lugar trabajo semana gobierno empresa número grupo problema agua dinero historia libro palabra noche casa familia ciudad escuela amigo música luz puerta camino río comida mercado jardín ventana madre padre maestro médico pueblo país idioma sueño salud energía naturaleza animal árbol montaña océano paz".split(),
    "ar": "يوم ماء بيت طفل إنسان عالم رجل امرأة يد رأس عين قلب عمل مدينة بلد لغة كتاب علم حقيقة سلام حب قوة صحة طعام سوق مدرسة معلم طبيب عائلة أب أم أخ أخت مطر شمس قمر نجم شجرة نهر بحر".split(),
}

_remote_cache: dict[str, list[str]] = {}

def _int_env(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        value = default
    return max(low, min(value, high))

def enabled() -> bool:
    return os.getenv("DICTIONARY_SEED_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}

def seed_languages() -> list[str]:
    raw = os.getenv("DICTIONARY_SEED_LANGS", DEFAULT_SEED_LANGS).strip().lower()
    if raw == "all":
        return list(ALL_SUPPORTED_LANGS)
    wanted = [normalize_lang(item.strip()) for item in raw.split(",") if item.strip()]
    return [item for item in dict.fromkeys(wanted) if item in ALPHABETS and item != "default"]

def per_minute() -> int:
    return _int_env("DICTIONARY_SEED_PER_MINUTE", 30, 1, 60)

def batch_size() -> int:
    return _int_env("DICTIONARY_SEED_BATCH", 20, 1, 100)

def idle_seconds() -> int:
    return _int_env("DICTIONARY_SEED_IDLE_SECONDS", 3600, 60, 86400)

def clean_word(raw, lang: str) -> str | None:
    word = normalise(str(raw or ""), lang).strip().lower()
    if not (2 <= len(word) <= 45):
        return None
    cleaned = word.replace("-", "")
    if not cleaned or not all(ch.isalpha() or ch.isidentifier() for ch in cleaned) or any(ch.isdigit() for ch in cleaned):
        return None
    return word

def _file_words(lang: str) -> list[str]:
    path = Path(os.getenv("DICTIONARY_SEED_DIR", "seed_words")) / f"{lang}.txt"
    try:
        return path.read_text(encoding="utf-8").splitlines()[:50000]
    except OSError:
        return []

async def _remote_words(client: httpx.AsyncClient, lang: str) -> list[str]:
    url = os.getenv(f"DICTIONARY_SEED_URL_{lang.upper()}", "").strip()
    if not url.lower().startswith("https://"):
        return []
    if lang in _remote_cache:
        return _remote_cache[lang]
    words: list[str] = []
    try:
        response = await client.get(url)
        if response.status_code == 200 and len(response.content) <= 2_000_000:
            words = [line.strip() for line in response.text.splitlines()[:50000]]
    except Exception:
        pass
    _remote_cache[lang] = words
    return words

async def _rows(db, statement):
    try:
        return (await db.execute(statement)).all()
    except Exception:
        await db.rollback()
        return []

async def gather_candidates(db, lang: str, want: int, extra_words=()) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()

    def take(words):
        for raw in words:
            word = clean_word(raw, lang)
            if word and word not in seen:
                seen.add(word)
                ordered.append(word)

    rows = await _rows(db, select(Search.query).order_by(Search.id.desc()).limit(3000))
    take(row[0] for row in rows if row[0] and len(str(row[0]).split()) == 1)

    rows = await _rows(db, select(Correction.corrected).limit(2000))
    take(row[0] for row in rows)

    take(STARTER_WORDS.get(lang, []))
    take(_file_words(lang))
    take(extra_words)

    rows = await _rows(db, (
        select(CrawlerWebsiteToken.normalized_token, func.count().label("n"))
        .where(CrawlerWebsiteToken.language == lang, CrawlerWebsiteToken.kind == "L")
        .group_by(CrawlerWebsiteToken.normalized_token)
        .order_by(func.count().desc()).limit(3000)
    ))
    take(row[0] for row in rows)

    rows = await _rows(db, select(NewsArticle.title).order_by(NewsArticle.id.desc()).limit(300))
    for row in rows:
        take(re.findall(r"[^\W\d_]+", str(row[0] or "").lower(), flags=re.UNICODE))

    rows = await _rows(db, (
        select(DictionaryLexicalToken.normalized_token, func.count().label("n"))
        .where(DictionaryLexicalToken.language == lang, DictionaryLexicalToken.token_type == "meaning")
        .group_by(DictionaryLexicalToken.normalized_token)
        .order_by(func.count().desc()).limit(3000)
    ))
    take(row[0] for row in rows)

    fresh: list[str] = []
    cutoff = datetime.now(timezone.utc) - timedelta(days=MISS_DAYS)
    for start in range(0, len(ordered), 400):
        chunk = ordered[start:start + 400]
        known = {row[0] for row in await _rows(db, select(DictionaryGridEntry.normalized_word).where(
            DictionaryGridEntry.language == lang,
            DictionaryGridEntry.normalized_word.in_(chunk)))}
        missed = set()
        for row in await _rows(db, select(DictionaryCache.word, DictionaryCache.cached_at).where(
                DictionaryCache.word.in_([f"{lang}:{word}" for word in chunk]),
                func.coalesce(DictionaryCache.definition, "") == "")):
            ts = row[1]
            if not ts:
                continue
            if getattr(ts, "tzinfo", None) is None:
                ts = ts.replace(tzinfo=timezone.utc)
            cut = cutoff if cutoff.tzinfo else cutoff.replace(tzinfo=timezone.utc)
            if ts > cut:
                missed.add(str(row[0]).split(":", 1)[-1])
        fresh += [word for word in chunk if word not in known and word not in missed]
        if len(fresh) >= want:
            break
    return fresh[:want]

async def _fetch_wiktionary_or_wiki(client: httpx.AsyncClient, lang: str, word: str):
    wikt_url = f"https://{lang}.wiktionary.org/api/rest_v1/page/definition/{quote(word, safe='')}"
    try:
        resp = await client.get(wikt_url)
        if resp.status_code == 200:
            data = resp.json()
            entries = data.get(lang) or next(iter(data.values()), []) if isinstance(data, dict) else []
            if isinstance(entries, list) and entries:
                first = entries[0]
                pos = str(first.get("partOfSpeech") or "")
                defs = first.get("definitions") or []
                if defs and isinstance(defs[0], dict):
                    raw_def = re.sub(r"<[^>]+>", "", str(defs[0].get("definition") or "")).strip()
                    if raw_def:
                        return "ok", {"word": word, "definition": raw_def[:1000], "phonetic": "", "part_of_speech": pos, "source": f"{lang}.wiktionary.org", "source_url": f"https://{lang}.wiktionary.org/wiki/{quote(word, safe='')}"}
    except Exception:
        pass
    wiki_url = f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quote(word, safe='')}"
    try:
        resp = await client.get(wiki_url)
        if resp.status_code == 200:
            data = resp.json()
            extract = str(data.get("extract") or "").strip()
            if extract and data.get("type") != "disambiguation":
                return "ok", {"word": word, "definition": extract[:1000], "phonetic": "", "part_of_speech": "encyclopedia", "source": f"{lang}.wikipedia.org", "source_url": (data.get("content_urls") or {}).get("desktop", {}).get("page")}
        elif resp.status_code == 404:
            return "miss", None
    except Exception:
        return "error", None
    return "miss", None


async def _fetch_datamuse_entry(client: httpx.AsyncClient, word: str):
    url = f"https://datamuse.com{quote(word, safe='')}&md=dp&max=1"
    try:
        resp = await client.get(url)
        if resp.status_code != 200:
            return "miss", None
        items = resp.json()
        if not isinstance(items, list) or not items:
            return "miss", None
        top = items[0]
        defs = top.get("defs") or []
        if not defs:
            return "miss", None
        parts = str(defs[0]).split("\t", 1)
        pos = parts[0] if len(parts) == 2 else ""
        defn = parts[1].strip() if len(parts) == 2 else parts[0].strip()
        if not defn:
            return "miss", None
        return "ok", {
            "word": word,
            "definition": defn[:1000],
            "phonetic": "",
            "part_of_speech": pos,
            "source": "datamuse.com",
            "source_url": f"https://datamuse.com{quote(word, safe='')}&md=d",
        }
    except Exception:
        return "error", None

async def fetch_entry(client: httpx.AsyncClient, lang: str, word: str):
    if lang in DICT_API_LANGUAGES:
        url = f"https://dictionaryapi.dev{lang}/{quote(word, safe='')}"
        try:
            response = await client.get(url)
            if response.status_code == 429:
                return "rate", None
            if response.status_code == 200:
                payload = response.json()
                definition, details = search_router._dictionary_payload(payload)
                if definition and details:
                    first = payload[0] if isinstance(payload, list) and payload and isinstance(payload[0], dict) else {}
                    urls = first.get("sourceUrls")
                    source_url = urls[0] if isinstance(urls, list) and urls and isinstance(urls[0], str) else None
                    return "ok", {"word": word, "definition": definition, "phonetic": details.get("phonetic") or "", "part_of_speech": details.get("part_of_speech") or "", "source": "dictionaryapi.dev", "source_url": source_url}
        except Exception:
            pass
    if lang == "en":
        st, ent = await _fetch_datamuse_entry(client, word)
        if st == "ok":
            return st, ent
    return await _fetch_wiktionary_or_wiki(client, lang, word)

async def persist_batch(lang: str, found: list, missed: list) -> int:
    async with async_session() as db:
        try:
            saved = 0
            for item in found:
                outcome, entry = await search_router._upsert_dictionary_entry(db, lang, item)
                if entry is None:
                    continue
                await search_router._rebuild_dictionary_lexical_indexes(db, entry)
                index_into_memory_grid(url=item.get("source_url") or f"lominii://dict/{lang}/{quote(item['word'], safe='')}", title=item["word"], content=f"{item['word']} ({item.get('part_of_speech') or lang}): {item['definition']}", language=lang, metadata={"source": item.get("source", "seeder"), "kind": "dictionary"})
                saved += 1
            now = datetime.now(timezone.utc)
            for word in missed:
                key = f"{lang}:{word}"[:255]
                row = (await db.execute(select(DictionaryCache).where(DictionaryCache.word == key))).scalar_one_or_none()
                if row is None:
                    db.add(DictionaryCache(word=key, definition="", language=lang, cached_at=now))
                elif not (row.definition or ""):
                    row.cached_at = now
            await db.flush()
            await search_router._create_dictionary_grid_snapshots(db, checkpoint_size=2000)
            await db.commit()
            return saved
        except Exception as exc:
            await db.rollback()
            STATE["last_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
            return 0

async def hydrate_memory_grid_from_existing_entries(limit: int = 2000) -> int:
    hydrated = 0
    try:
        async with async_session() as db:
            rows = (await db.execute(select(DictionaryGridEntry).limit(limit))).scalars().all()
            for row in rows:
                word = getattr(row, "normalized_word", "") or ""
                lang = getattr(row, "language", "en") or "en"
                defn = getattr(row, "definition", "") or ""
                if not word or not defn:
                    continue
                res = index_into_memory_grid(url=f"lominii://dict/{lang}/{quote(word, safe='')}", title=word, content=f"{word} ({lang}): {defn}", language=lang, metadata={"source": "dictionary_grid_entry", "kind": "dictionary"})
                if res.get("indexed") and not res.get("cached"):
                    hydrated += 1
    except Exception:
        pass
    return hydrated

async def seed_language(client: httpx.AsyncClient, lang: str) -> int:
    extra = await _remote_words(client, lang)
    async with async_session() as db:
        words = await gather_candidates(db, lang, batch_size(), extra)
    stats = STATE["languages"].setdefault(lang, {"indexed": 0, "no_entry": 0, "complete": False, "last_word": None})
    if not words:
        stats["complete"] = True
        return 0
    stats["complete"] = False
    found, missed, limited = [], [], False
    for word in words:
        status, entry = await fetch_entry(client, lang, word)
        stats["last_word"] = word
        if status == "ok":
            found.append(entry)
        elif status == "miss":
            missed.append(word)
        elif status == "rate":
            limited = True
            await asyncio.sleep(120)
            break
        await asyncio.sleep(60.0 / per_minute())
    saved = await persist_batch(lang, found, missed)
    stats["indexed"] += saved
    stats["no_entry"] += len(missed)
    STATE["last_batch_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds") + "Z"
    return 1 if limited else saved + len(missed)

async def _acquire_lock():
    try:
        connection = await engine.connect()
        got = (await connection.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": LOCK_KEY})).scalar()
        await connection.commit()
        if got:
            return connection
        await connection.close()
    except Exception:
        pass
    return None

async def run_dictionary_seeder() -> None:
    STATE["enabled"] = enabled()
    await hydrate_memory_grid_from_existing_entries(limit=3000)
    if not enabled():
        return
    languages = seed_languages()
    if not languages:
        return
    await asyncio.sleep(15)
    lock = await _acquire_lock()
    if lock is None:
        return
    STATE["running"] = True
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=4.0), headers={"User-Agent": "LOMINII-multilingual-seeder/2.0"}) as client:
            while True:
                progress = 0
                for lang in languages:
                    try:
                        progress += await seed_language(client, lang)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        STATE["last_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
                await asyncio.sleep(5 if progress else idle_seconds())
    finally:
        STATE["running"] = False
        try:
            await lock.close()
        except Exception:
            pass
