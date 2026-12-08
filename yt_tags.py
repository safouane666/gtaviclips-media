"""Add search tags to our YouTube Shorts (Buffer can't send tags) and optionally set the channel trailer.

Runs hourly in GitHub Actions after the scheduler: every upload that has no tags yet gets a tag set built from
its own title/description (GTA 6 base tags + streamer + topic). Needs the youtube.force-ssl scope.
  py yt_tags.py                 tag every untagged upload (newest 200)
  py yt_tags.py --dry           print the tags without saving
  py yt_tags.py --trailer ID    set the channel trailer (plays for non-subscribers on the channel page)
"""
import argparse, json, re, sys, urllib.error, urllib.request
from yt_monitor import access_token, get, DATA

BASE = ["GTA 6", "GTA VI", "GTA 6 gameplay", "GTA 6 funny moments", "GTA 6 clips", "Grand Theft Auto 6",
        "Grand Theft Auto VI", "GTA 6 streamer", "GTA 6 shorts", "Vice City", "Leonida", "Lucia", "Jason",
        "GTA 6 highlights", "GTA 6 reaction", "GTA 6 best moments", "Rockstar Games", "gaming shorts"]
GENERIC = {"gta6", "gta6gameplay", "gtavi", "gaming", "shorts", "fyp", "gta", "foryou", "funny", "vicecity"}
STOP = set("the a an and or of to in on at for with is was his her their its it this that he she they who from by "
           "gets got just into out up as be has have had are you your not no so all after when what why how tries try goes makes finds found bad idea first most".split())
LIMIT = 480  # YouTube caps the tag list at 500 characters (counting commas and quotes)


def send(tok, method, url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method=method,
                                 headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        return {"error": e.read().decode()[:500]}


def streamer_of(desc):
    for pat in (r"Clip from (.+?)'s GTA", r"[Cc]redit:\s*([^(\n]+?)\s*\(", r"twitch\.tv/(\w+)", r"youtube\.com/@?(\w+)"):
        m = re.search(pat, desc)
        if m: return m.group(1).strip()
    return None


def clean(s):
    s = re.sub(r"#\w+", "", s)
    s = s.encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^\w' &!?-]", " ", s)).strip()


def tags_for(title, desc):
    tags, who = [], streamer_of(desc)
    if who:
        tags += [who, f"{who} GTA 6", f"{who} GTA 6 stream", f"{who} funny moments"]
    t = clean(title)
    if t: tags.append(t[:100])
    for h in re.findall(r"#(\w+)", desc):
        if h.lower() not in GENERIC and (not who or h.lower() != who.lower().replace(" ", "")): tags.append(h)
    words = [w for w in re.findall(r"[A-Za-z]+", t) if w.lower() not in STOP and len(w) > 3 and not w.lower().endswith(("ed", "ing"))
             and (not who or w.lower() not in who.lower())]
    tags += [f"GTA 6 {w.lower()}" for w in words[:4]]
    tags += BASE
    out, seen, size = [], set(), 0
    for x in tags:
        x = x.replace(",", "").replace("<", "").replace(">", "").strip()
        k = x.lower()
        if not x or k in seen: continue
        cost = len(x) + 1 + (2 if " " in x else 0)
        if size + cost > LIMIT: continue
        out.append(x); seen.add(k); size += cost
    return out


def uploads(tok):
    ch = get(tok, DATA + "channels", part="contentDetails", mine="true")["items"][0]
    pl, ids, page = ch["contentDetails"]["relatedPlaylists"]["uploads"], [], None
    while len(ids) < 200:
        p = {"part": "contentDetails", "playlistId": pl, "maxResults": 50}
        if page: p["pageToken"] = page
        r = get(tok, DATA + "playlistItems", **p)
        ids += [i["contentDetails"]["videoId"] for i in r.get("items", [])]
        page = r.get("nextPageToken")
        if not page: break
    return ids


def tag_all(tok, dry=False, force=False):
    ids, done = uploads(tok), 0
    for i in range(0, len(ids), 50):
        for v in get(tok, DATA + "videos", part="snippet,status", id=",".join(ids[i:i + 50])).get("items", []):
            sn = v["snippet"]
            if sn.get("tags") and not force: continue
            if v.get("status", {}).get("uploadStatus") not in (None, "processed", "uploaded"): continue
            tags = tags_for(sn["title"], sn.get("description", ""))
            print(v["id"], sn["title"][:60], "->", ", ".join(tags), flush=True)
            if dry: continue
            body = {"id": v["id"], "snippet": {"title": sn["title"], "description": sn.get("description", ""),
                                               "categoryId": sn["categoryId"], "tags": tags,
                                               **({"defaultLanguage": sn["defaultLanguage"]} if sn.get("defaultLanguage") else {})}}
            r = send(tok, "PUT", DATA + "videos?part=snippet", body)
            if "error" in r:  # most likely the login lacks write access - stop, don't burn quota on the rest
                print("  FAILED:", r["error"], flush=True); print(f"tagged {done} video(s)"); return done
            done += 1
    print(f"tagged {done} video(s)")
    return done


def set_trailer(tok, vid):
    ch = get(tok, DATA + "channels", part="brandingSettings", mine="true")["items"][0]
    bs = ch["brandingSettings"]
    bs.setdefault("channel", {})["unsubscribedTrailer"] = vid
    r = send(tok, "PUT", DATA + "channels?part=brandingSettings", {"id": ch["id"], "brandingSettings": bs})
    print("trailer:", r.get("error") or r.get("brandingSettings", {}).get("channel", {}).get("unsubscribedTrailer"))
    return "error" not in r


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true"); ap.add_argument("--force", action="store_true")
    ap.add_argument("--trailer")
    a = ap.parse_args()
    tok = access_token()
    if a.trailer: sys.exit(0 if set_trailer(tok, a.trailer) else 1)
    tag_all(tok, a.dry, a.force)
