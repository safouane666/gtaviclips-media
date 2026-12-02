"""YouTube channel monitor (read-only OAuth). Writes a JSON snapshot + prints a readable summary.

Credentials: env YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN (GitHub Actions), else E:\\Clips\\.secrets files.
  py yt_monitor.py [--days 28] [--out snapshot.json] [--retention N]   (retention curves for the top N videos)
Note: YouTube Analytics data lags ~1-2 days; the Data API view counts are live.
"""
import argparse, datetime as dt, json, os, pathlib, urllib.parse, urllib.request

SEC = pathlib.Path(r"E:\Clips\.secrets")


def access_token():
    cid, cs, rt = (os.environ.get(k) for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"))
    if not rt:
        c = json.loads((SEC / "youtube_client.json").read_text())["installed"]
        cid, cs = c["client_id"], c["client_secret"]
        rt = json.loads((SEC / "youtube_token.json").read_text())["refresh_token"]
    data = urllib.parse.urlencode({"client_id": cid, "client_secret": cs, "refresh_token": rt,
                                   "grant_type": "refresh_token"}).encode()
    return json.load(urllib.request.urlopen("https://oauth2.googleapis.com/token", data=data))["access_token"]


def get(tok, base, **params):
    req = urllib.request.Request(base + "?" + urllib.parse.urlencode(params), headers={"Authorization": f"Bearer {tok}"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        return {"error": e.read().decode()[:400]}


DATA, ANA = "https://www.googleapis.com/youtube/v3/", "https://youtubeanalytics.googleapis.com/v2/reports"


def rows(r):
    if "error" in r: return {"error": r["error"]}
    h = [c["name"] for c in r.get("columnHeaders", [])]
    return [dict(zip(h, x)) for x in r.get("rows", []) or []]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--days", type=int, default=28)
    ap.add_argument("--out"); ap.add_argument("--retention", type=int, default=0); a = ap.parse_args()
    tok = access_token()
    end = dt.date.today(); start = end - dt.timedelta(days=a.days)
    rng = dict(ids="channel==MINE", startDate=start.isoformat(), endDate=end.isoformat())
    ch = get(tok, DATA + "channels", part="snippet,statistics,contentDetails", mine="true")["items"][0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, page = [], None
    while True:
        r = get(tok, DATA + "playlistItems", part="contentDetails", playlistId=uploads, maxResults=50, **({"pageToken": page} if page else {}))
        ids += [i["contentDetails"]["videoId"] for i in r.get("items", [])]
        page = r.get("nextPageToken")
        if not page: break
    vids = {}
    for i in range(0, len(ids), 50):
        for v in get(tok, DATA + "videos", part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50])).get("items", []):
            s = v["statistics"]
            vids[v["id"]] = {"title": v["snippet"]["title"], "published": v["snippet"]["publishedAt"][:16],
                             "views": int(s.get("viewCount", 0)), "likes": int(s.get("likeCount", 0)),
                             "comments": int(s.get("commentCount", 0))}
    per_video = rows(get(tok, ANA, metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,shares,comments,subscribersGained",
                         dimensions="video", sort="-views", maxResults=200, **rng))
    if isinstance(per_video, list):
        for r in per_video:
            if r["video"] in vids: vids[r["video"]]["analytics"] = {k: v for k, v in r.items() if k != "video"}
    snap = {
        "taken": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "channel": {"title": ch["snippet"]["title"], **{k: int(v) for k, v in ch["statistics"].items() if str(v).isdigit()}},
        "range": [rng["startDate"], rng["endDate"]],
        "daily": rows(get(tok, ANA, metrics="views,estimatedMinutesWatched,subscribersGained", dimensions="day", sort="day", **rng)),
        "traffic": rows(get(tok, ANA, metrics="views", dimensions="insightTrafficSourceType", sort="-views", **rng)),
        "countries": rows(get(tok, ANA, metrics="views", dimensions="country", sort="-views", maxResults=10, **rng)),
        "age_gender": rows(get(tok, ANA, metrics="viewerPercentage", dimensions="ageGroup,gender", **rng)),
        "videos": vids,
    }
    if a.retention:
        top = sorted(vids, key=lambda k: -vids[k]["views"])[:a.retention]
        for k in top:
            vids[k]["retention"] = rows(get(tok, ANA, metrics="audienceWatchRatio,relativeRetentionPerformance",
                                            dimensions="elapsedVideoTimeRatio", filters=f"video=={k}", **rng))
    if a.out: pathlib.Path(a.out).write_text(json.dumps(snap, indent=1, ensure_ascii=False), encoding="utf-8")
    c = snap["channel"]
    print(f"{c['title']}: {c.get('subscriberCount')} subs, {c.get('viewCount')} views, {c.get('videoCount')} videos")
    for k in sorted(vids, key=lambda k: -vids[k]["views"])[:15]:
        v = vids[k]; an = v.get("analytics", {})
        print(f"{v['views']:>6} views  {an.get('averageViewPercentage', '-'):>6}% watched  +{an.get('subscribersGained', 0)} subs  {v['published'][:10]}  {v['title'][:60]}")
    print("traffic:", snap["traffic"]); print("countries:", snap["countries"])


if __name__ == "__main__":
    main()
