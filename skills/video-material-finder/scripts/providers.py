from __future__ import annotations

import json
import os
import re
import time
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit
from html.parser import HTMLParser

from core import Blocked, Candidate, allowed_host, https, interval, number, simple_text


def license_fields(url, label):
    if allowed_host(url, ("creativecommons.org",)):
        path = urlsplit(url).path
        if re.fullmatch(r"/publicdomain/(?:zero|mark)/1\.0/?", path):
            return "public_domain", "Source declares public-domain status or CC0. Check jurisdiction and third-party rights."
        if re.fullmatch(r"/licenses/by(?:-sa)?/[1-4]\.[05](?:/[a-z-]+)?/?", path):
            return "licensed", "Credit author and source, link license and note edits. BY-SA has share-alike conditions for adaptations."
    return "unknown", "No supported license permitting this edit was established at the source."


def media_link(url, hosts):
    # Some historical API records still return an HTTP URL for an HTTPS host.
    if isinstance(url, str) and url.startswith("http://"):
        url = "https://" + url[7:]
    return url if allowed_host(url, hosts) else ""


def commons(rt, query, limit, seg):
    base = "https://commons.wikimedia.org/w/api.php"
    fields = {"prop": "imageinfo", "iiprop": "url|mime|extmetadata", "format": "json"}
    params = {"action": "query"}
    if query.startswith("File:"):
        params["titles"] = query
    else:
        params.update({"generator": "search", "gsrsearch": "filetype:video " + query, "gsrnamespace": 6, "gsrlimit": limit})
    encoded = urlencode({**params, **fields}, quote_via=quote)
    raw = rt.json("commons", base + "?" + encoded)
    rows = raw.get("query", {}).get("pages", {})
    for row in sorted(rows.values(), key=lambda x: x.get("index", 0)):
        i = next(iter(row.get("imageinfo", [])), {})
        mime = i.get("mime", "")
        if not (mime.startswith("video/") or (mime == "application/ogg" and row["title"].lower().endswith(".ogv"))):
            continue
        page = i.get("descriptionurl", "")
        if not allowed_host(page, ("commons.wikimedia.org",)):
            continue
        def meta(name):
            return simple_text(i.get("extmetadata", {}).get(name, {}).get("value"))
        link, label = media_link(meta("LicenseUrl"), ("creativecommons.org",)), meta("LicenseShortName")
        rights, note = license_fields(link, label)
        if meta("License") == "pd" and meta("Copyrighted").lower() == "false":
            rights, note = "public_domain", "Commons file page declares public domain. Retain the source and check jurisdiction and third-party rights."
        if meta("Restrictions"):
            rights, note = "unknown", "Source lists additional restrictions: " + meta("Restrictions")
        yield Candidate("commons", str(row["pageid"]), row["title"][5:], page, "archive",
                        meta("ImageDescription"), meta("DateTimeOriginal"), meta("Artist"),
                        media_link(i.get("url"), ("upload.wikimedia.org",)), link, label,
                        rights, note, credit=meta("Artist") or meta("Credit"), evidence_url=page)


def commons_file_titles(seg):
    for url in seg.get("commons_files", []):
        if not allowed_host(url, ("commons.wikimedia.org",)):
            raise ValueError("commons_files requires a Commons HTTPS file page")
        title = unquote(urlsplit(url).path.removeprefix("/wiki/"))
        if not title.startswith("File:") or "|" in title:
            raise ValueError("commons_files requires a single File: title per URL")
        yield title


def archive(rt, query, limit, seg):
    cleaned = " ".join(re.findall(r"[\w'-]+", query, flags=re.UNICODE))
    if not cleaned:
        return
    raw = rt.json("archive", "https://archive.org/advancedsearch.php", params={
        "q": "mediatype:movies AND (" + cleaned + ")", "output": "json", "rows": limit,
        "fl[]": ["identifier", "title", "description", "date", "creator", "licenseurl"],
    })
    for row in raw.get("response", {}).get("docs", []):
        item = row.get("identifier", "")
        if not re.fullmatch(r"[\w.-]+", item):
            continue
        page = "https://archive.org/details/" + quote(item, safe="")
        link = row.get("licenseurl", "")
        if isinstance(link, list):
            link = link[0] if len(link) == 1 else ""
        link = media_link(link, ("creativecommons.org",))
        rights, note = license_fields(link, "")
        yield Candidate("archive", item, simple_text(row.get("title")) or item, page, "archive",
                        simple_text(row.get("description")), simple_text(row.get("date")),
                        simple_text(row.get("creator")), license_url=link, license_label=link,
                        rights=rights, rights_note=note, credit=simple_text(row.get("creator")), evidence_url=page)


def nasa(rt, query, limit, seg):
    raw = rt.json("nasa", "https://images-api.nasa.gov/search", params={
        "q": query, "media_type": "video", "page_size": limit,
    })
    for row in raw.get("collection", {}).get("items", []):
        d = next(iter(row.get("data", [])), {})
        if not d.get("nasa_id"):
            continue
        page = "https://images.nasa.gov/details/" + quote(d["nasa_id"], safe="")
        yield Candidate("nasa", d["nasa_id"], d.get("title") or d["nasa_id"], page, "archive",
                        d.get("description", ""), d.get("date_created", ""), d.get("center", ""),
                        rights_note="Check item credits and third-party material under NASA media guidelines.",
                        evidence_url="https://www.nasa.gov/nasa-brand-center/images-and-media/")


NASA_MEDIA_POLICY = "https://www.nasa.gov/nasa-brand-center/images-and-media/"


class PublishedLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.title = ""
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        self.links += [v for k, v in attrs if k in {"href", "src"} and v]

    def handle_data(self, data):
        if self.in_title:
            self.title += data

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False


def nasa_resources(rt, seg):
    for row in seg.get("nasa_resources", []):
        page = row["url"]
        parsed = urlsplit(page)
        science = parsed.hostname == "science.nasa.gov" and parsed.path.startswith("/resource/")
        goddard = parsed.hostname == "nssdc.gsfc.nasa.gov" and parsed.path.startswith("/planetary/")
        if not https(page) or not (science or goddard):
            raise ValueError("nasa_resources must point to official NASA Science or Goddard archive pages")
        text = rt.json("nasa", page, text=True)
        reader = PublishedLinks()
        reader.feed(text)
        links = [urljoin(page, link) for link in reader.links]
        media = [link for link in links if allowed_host(link, ("nasa.gov",)) and urlsplit(link).path.lower().endswith(".mp4")]
        if not media:
            raise Blocked("NASA page did not expose a direct MP4 download")
        # Scope the accepted attribution to the exact credit value on the official page.
        # Agent still checks the particular asset and any notices on the page.
        page_text = simple_text(text)
        attribution = re.search(r"\bCredit\s+NASA\b", page_text, re.I)
        if goddard:
            attribution = re.search(r"Author/Curator:.*?NASA Goddard Space Flight Center", page_text, re.I)
        if row.get("credit_confirmed") != "NASA" or not attribution:
            raise Blocked("explicit NASA-only credit not confirmed")
        target = row.get("media_url", media[0])
        if target not in media:
            raise Blocked("requested video is not published on the NASA source page")
        start, end = number(row.get("start")), number(row.get("end"))
        if start is not None and start < 0:
            raise ValueError("Negative source time")
        yield Candidate("nasa_resource", page, reader.title.removesuffix(" - NASA Science"), page, "archive",
                        row.get("description", ""), row.get("date", ""), "NASA", target,
                        NASA_MEDIA_POLICY, "NASA media guidelines", "public_domain",
                        "Official NASA-credited asset with publisher download. Retain credit and observe NASA usage conditions.",
                        start_hint=start, end_hint=end if interval(start, end) else None, credit="NASA",
                        evidence_url=page, route="publisher_download")


def loc(rt, query, limit, seg):
    raw = rt.json("loc", "https://www.loc.gov/film-and-videos/", params={"q": query, "fo": "json", "c": limit})
    for row in raw.get("results", [])[:limit]:
        page = media_link(row.get("id"), ("loc.gov",))
        if not page:
            continue
        yield Candidate("loc", page, simple_text(row.get("title")), page, "archive",
                        simple_text(row.get("description")), simple_text(row.get("date")),
                        rights_note="Check the individual LoC Rights & Access statement.", evidence_url=page)


def resolve_archive(rt, candidate):
    item = quote(candidate.external_id, safe="")
    raw = rt.json("archive", "https://archive.org/metadata/" + item)
    meta = raw.get("metadata", {})
    if (str(meta.get("access-restricted-item", "")).lower() == "true" or str(raw.get("is_dark", "")).lower() == "true"):
        raise Blocked("archive item restricted")
    link = meta.get("licenseurl", "")
    if isinstance(link, list):
        link = link[0] if len(link) == 1 else ""
    actual = media_link(link, ("creativecommons.org",))
    if actual != candidate.license_url or meta.get("rights"):
        raise Blocked("archive item rights require individual review")
    files = [f for f in raw.get("files", []) if f.get("name", "").lower().endswith((".mp4", ".webm", ".ogv"))
             and str(f.get("private", "")).lower() != "true"]
    if not files:
        raise Blocked("no unrestricted video file")
    def size(f):
        return int(f["size"]) if str(f.get("size", "")).isdigit() else 0
    modest = [f for f in files if 0 < size(f) <= 100 * 1024 * 1024]
    f = max(modest, key=lambda x: (x.get("source") == "original", size(x))) if modest else min(files, key=size)
    return "https://archive.org/download/" + item + "/" + quote(f["name"], safe="")


def pexels(rt, query, limit, seg):
    key = os.getenv("VMF_PEXELS_KEY")
    if not key:
        raise Blocked("VMF_PEXELS_KEY missing")
    rows = rt.json("pexels", "https://api.pexels.com/videos/search",
                   params={"query": query, "per_page": min(limit, 15)}, headers={"Authorization": key})
    for row in rows.get("videos", []):
        page = row.get("url", "")
        if not allowed_host(page, ("pexels.com",)):
            continue
        files = [f for f in row.get("video_files", []) if f.get("file_type") == "video/mp4"
                 and media_link(f.get("link"), ("pexels.com",))]
        if not files:
            continue
        file = max(files, key=lambda f: (f.get("height") or 0) * (f.get("width") or 0))
        creator = (row.get("user") or {}).get("name", "")
        title = urlsplit(page).path.strip("/").split("/")[-1].replace("-", " ")
        yield Candidate("pexels", str(row["id"]), title, page, "stock", creator=creator,
                        media_url=file["link"], license_url="https://www.pexels.com/license/",
                        license_label="Pexels License", rights="licensed", credit=creator + " / Pexels",
                        rights_note="Use as part of an edited project under the Pexels license and API terms.",
                        evidence_url=page, duration=number(row.get("duration")))


def pixabay(rt, query, limit, seg):
    key = os.getenv("VMF_PIXABAY_KEY")
    if not key:
        raise Blocked("VMF_PIXABAY_KEY missing")
    raw = rt.json("pixabay", "https://pixabay.com/api/videos/",
                  params={"key": key, "q": query, "per_page": max(3, limit), "video_type": "film", "safesearch": "true"})
    for row in raw.get("hits", [])[:limit]:
        page = row.get("pageURL", "")
        if not allowed_host(page, ("pixabay.com",)):
            continue
        media = next((v.get("url") for k in ("large", "medium", "small", "tiny")
                      if (v := row.get("videos", {}).get(k)) and media_link(v.get("url"), ("pixabay.com",))), "")
        yield Candidate("pixabay", str(row["id"]), row.get("tags", ""), page, "stock",
                        creator=row.get("user", ""), media_url=media,
                        license_url="https://pixabay.com/service/license-summary/", license_label="Pixabay Content License",
                        rights="licensed", credit=row.get("user", "") + " / Pixabay",
                        rights_note="Use in an edited project. Pixabay prohibits systematic mass downloads and standalone redistribution.",
                        evidence_url=page, duration=number(row.get("duration")))


def filmot(rt, query, limit, seg):
    key = os.getenv("VMF_FILMOT_KEY")
    if not key:
        raise Blocked("VMF_FILMOT_KEY missing")
    params = {"query": query, "perPageCount": min(limit, 15), "format": "json", "getSnippets": 1}
    if seg.get("language"):
        params["lang"] = seg["language"]
    data = rt.json("filmot", "https://apiv1.filmot.com/api/v1/getsubtitlesearch",
                   params=params, headers={"X-API-Key": key}, paid=True)
    for row in data.get("result", [])[:limit]:
        video = row.get("id") or row.get("videoID", "")
        if not re.fullmatch(r"[\w-]{11}", video):
            continue
        hits = row.get("hits") or row.get("snippets") or []
        for hit in hits[:2]:
            matches = hit.get("matches") or []
            start = number(matches[0].get("start")) if matches else number(hit.get("start"))
            dur = number(hit.get("dur"))
            end = number(hit.get("end")) if "end" in hit else (start + dur if start is not None and dur else None)
            if start is not None and (start < 0 or (end is not None and end <= start)):
                continue
            context = hit.get("context") or " ".join(str(hit.get(field) or "") for field in ("ctx_before", "token", "ctx_after"))
            page = "https://www.youtube.com/watch?v=" + video
            yield Candidate("filmot", video, row.get("title", ""), page, "speech",
                            date=row.get("uploaddate") or row.get("uploadDate", ""), creator=row.get("channelname") or row.get("channelName", ""),
                            snippet=simple_text(context), start_hint=start, end_hint=end, rights="restricted",
                            rights_note="Subtitle index only. Require publisher evidence and playback to confirm speaker and wording.",
                            evidence_url="https://filmot.com/video/" + video)


def clock_seconds(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,3}:\d{2}:\d{2}(?:[.,]\d+)?", value):
        return None
    h, m, s = value.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def find_scene(rt, query, limit, seg):
    key = os.getenv("VMF_FIND_SCENE_TOKEN")
    if not key:
        raise Blocked("VMF_FIND_SCENE_TOKEN missing")
    base = "https://api.find-scene.com/api/"
    def call(path, data):
        result = rt.json("find_scene", base + path, data={"_token": key, **data}, paid=True).get("result", {})
        if "error" in result:
            raise Blocked("Find-Scene returned an application error")
        return result
    if seg["kind"] == "quote":
        exact = seg.get("quote")
        if not exact or len(exact) < 6:
            return
        result = call("quote_to_movie", {"quote": exact})
        for guess in result.get("candidates", [])[:min(2, limit)]:
            if not isinstance(guess, str) or not guess.strip():
                continue
            raw = guess.strip()
            match = re.fullmatch(r"(.+?)\s*\((\d{4})\)", raw)
            title, year = (match.group(1), match.group(2)) if match else (raw, "")
            page = "https://www.imdb.com/find/?" + urlencode({"q": raw})
            lead = Candidate("find_scene", raw, title, page, "fiction", date=year, rights="restricted",
                             rights_note="Catalog lead. Obtain the exact edition from the distributor and verify dialogue and access.",
                             evidence_url="https://find-scene.com/docs/")
            try:
                params = {"title": title}
                if year:
                    params["year"] = int(year)
                if seg.get("language"):
                    params["language"] = seg["language"]
                op = call("get_text_source", params).get("operationId", "")
                if not re.fullmatch(r"[\w-]{1,120}", op):
                    raise Blocked("subtitle operation ID unavailable")
                for attempt in range(3):
                    if attempt:
                        time.sleep(1)
                    state = rt.json("find_scene", base + "operation/" + op, paid=True, ttl=0)
                    if state.get("status") not in {"in_progress", "pending", "running"}:
                        break
                payload = state.get("result")
                if isinstance(payload, str):
                    try:
                        payload = json.loads(payload)
                    except ValueError:
                        payload = {}
                tracks = (payload or {}).get("textSourceHashes", []) if isinstance(payload, dict) else []
                token = next((t for t in tracks if isinstance(t, str) and re.fullmatch(r"text-[0-9a-fA-F]{10}", t)), None)
                if not token:
                    raise Blocked("no completed subtitle source")
                hit = call("search_phrase", {"textSourceHash": token, "phrase": exact, "maxOccurrences": 2})
                for occurrence in hit.get("occurrences", [])[:2]:
                    start = clock_seconds(occurrence.get("time"))
                    end = clock_seconds(occurrence.get("rangeEnd"))
                    if start is not None:
                        yield Candidate("find_scene", raw, title, page, "fiction", date=year, rights="restricted",
                                        rights_note="Subtitle index timing; check against the distributor's exact edition.",
                                        snippet=simple_text(occurrence.get("srt")), start_hint=start,
                                        end_hint=end if interval(start, end) else None,
                                        evidence_url="https://find-scene.com/docs/")
            except Blocked as exc:
                rt.event(event="film_subtitle_blocked", provider="find_scene", segment=seg["id"], reason=str(exc))
            yield lead
        return
    result = call("find_by_scene_description", {"query": query, "nResults": limit})
    for row in result.get("results", [])[:limit]:
        matches = row.get("query") if isinstance(row.get("query"), dict) else {}
        imdb = row.get("imdb") or matches.get("imdb") or ""
        valid_imdb = isinstance(imdb, str) and re.fullmatch(r"tt\d+", imdb)
        title = matches.get("title") or row.get("title") or (imdb if valid_imdb else "")
        if not title:
            continue
        page = "https://www.imdb.com/title/" + imdb + "/" if valid_imdb else "https://www.imdb.com/find/?" + urlencode({"q": title})
        start, end = clock_seconds(row.get("time")), number(row.get("endTime"))
        yield Candidate("find_scene", (imdb if valid_imdb else title) + ":" + str(row.get("videoSourceHash", "")),
                        title, page, "fiction", simple_text(row.get("description") or row.get("caption")),
                        str(matches.get("year") or row.get("year") or ""), start_hint=start, end_hint=end if interval(start, end) else None,
                        rights="restricted", rights_note="Visual index match. Verify exact cut, footage and license before use.",
                        evidence_url="https://find-scene.com/docs/")


# Metadata providers never claim visual verification. A provider kind is a routing hint.
PROVIDERS = {
    "commons": (commons, {"event", "visual", "emotion", "stock", "speaker", "quote"}, "public"),
    "archive": (archive, {"event", "visual", "emotion", "stock", "speaker", "quote"}, "public"),
    "nasa": (nasa, {"event", "visual", "stock", "speaker"}, "public"),
    "loc": (loc, {"event", "stock", "speaker"}, "opt_in"),
    "pexels": (pexels, {"visual", "emotion", "stock"}, "key"),
    "pixabay": (pixabay, {"visual", "emotion", "stock"}, "key"),
    "filmot": (filmot, {"speaker", "quote"}, "budget"),
    "find_scene": (find_scene, {"visual", "emotion", "quote"}, "budget"),
}
MEDIA_HOSTS = {
    "commons": ("upload.wikimedia.org",),
    "nasa_resource": ("nasa.gov",),
    "archive": ("archive.org",),
    "pexels": ("pexels.com",),
    "pixabay": ("pixabay.com",),
}
KEYS = {"pexels": "VMF_PEXELS_KEY", "pixabay": "VMF_PIXABAY_KEY",
        "find_scene": "VMF_FIND_SCENE_TOKEN", "filmot": "VMF_FILMOT_KEY"}

