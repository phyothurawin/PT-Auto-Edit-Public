"""Coverr stock media API shared by Storyboard and Livestream Clip Tool."""
import http.client
import json
import re
import shutil
import socket
import urllib.error
import urllib.parse
import urllib.request


USER_AGENT = "PT-Auto-Edit/1.0"


class _AnyAddressConnection(http.client.HTTPSConnection):
    """Cloudflare answers with several edges; on some networks one edge never completes TLS."""

    def connect(self):
        if self._tunnel_host:
            # A configured proxy needs the usual CONNECT tunnel; only direct calls try each edge.
            return super().connect()
        last = None
        attempt = min(self.timeout or 8, 8)
        for family, socktype, proto, _, address in socket.getaddrinfo(self.host, self.port, 0, socket.SOCK_STREAM):
            sock = socket.socket(family, socktype, proto)
            sock.settimeout(attempt)
            try:
                sock.connect(address)
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
                self.sock.settimeout(self.timeout)
                return
            except OSError as exc:
                last = exc
                sock.close()
        raise last or OSError(f"No reachable address for {self.host}")


class _Handler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_AnyAddressConnection, req, context=self._context)


OPENER = urllib.request.build_opener(_Handler())


def _open(req, timeout):
    return OPENER.open(req, timeout=timeout)


def api(path, token, method="GET"):
    # Cloudflare answers urllib's default agent with 403 (error 1010), so name the app.
    req = urllib.request.Request("https://api.coverr.co/videos" + path, method=method,
                                 headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    req.add_unredirected_header("x-api-key", token)
    try:
        with _open(req, 45) as response:
            return None if method == "PATCH" else json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise ValueError("Coverr rejected the key. Check Coverr under API settings.") from exc
        if exc.code == 429:
            raise ValueError("Coverr's request limit was reached. Try later or use saved footage.") from exc
        raise ValueError(f"Coverr returned HTTP {exc.code}. Try another shot or try again later.") from exc
    except (OSError, ValueError) as exc:
        raise ValueError("Could not read Coverr's response. Check your connection and try again.") from exc


def _https(value):
    if isinstance(value, str):
        parsed = urllib.parse.urlsplit(value)
        if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password:
            return value
    return ""


def _coverr_source(video):
    creator = video.get("contributor") or video.get("creator") or video.get("author") or video.get("user") or {}
    if isinstance(creator, str):
        creator = {"name": creator}
    page = _https(video.get("page_url") or video.get("permalink"))
    slug = video.get("slug")
    if not page and slug:
        page = "https://coverr.co/videos/" + urllib.parse.quote(str(slug), safe="-_")
    return {"provider": "coverr", "id": video["id"], "title": video.get("title") or video["id"],
            "page": page or "https://coverr.co", "author": creator.get("name") or creator.get("username") or "",
            "profile": _https(creator.get("profile_url") or creator.get("url"))}


def _free_coverr_video(video):
    return (isinstance(video, dict) and isinstance(video.get("id"), str)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", video["id"])
            and not (video.get("is_premium") or video.get("is_sponsored")))


def search(query, orientation, token, *, get=api):
    query = str(query).strip()[:500]
    if not query:
        raise ValueError("Describe the shot to find on Coverr.")
    filters = "is_premium:false"
    if orientation in ("portrait","landscape"):
        filters += ",is_vertical:" + ("true" if orientation == "portrait" else "false")
    params = urllib.parse.urlencode({"query": query, "filter": filters, "page_size": 3, "urls": "true"})
    data = get("?" + params, token)
    if not isinstance(data, dict) or not isinstance(data.get("hits"), list):
        raise ValueError("Coverr returned an unexpected search response.")
    return [{**_coverr_source(v), "image": _https(v.get("poster") or v.get("thumbnail")),
             "preview": _https((v.get("urls") or {}).get("mp4_preview"))}
            for v in data["hits"] if _free_coverr_video(v)]


def validate_id(video_id):
    if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", video_id):
        raise ValueError("Choose a Coverr shot from the search results.")


def download(video_id, token, file, *, get=api):
    validate_id(video_id)
    path = "/" + video_id
    video = get(path, token)
    if not _free_coverr_video(video) or video["id"] != video_id:
        raise ValueError("This Coverr shot is no longer available as free footage.")
    urls = video.get("urls") or {}
    # Fetch the regular MP4 and report the completed download separately.
    media = _https(urls.get("mp4"))
    url = media or _https(urls.get("mp4_download"))
    if not url:
        raise ValueError("Coverr did not supply a downloadable MP4 for this shot.")
    try:
        media_req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with _open(media_req, 90) as response, file.open("wb") as out:
            shutil.copyfileobj(response, out)
    except OSError as exc:
        raise ValueError("The Coverr video download failed. Try adding the shot again.") from exc
    if media:
        get(path + "/stats/downloads", token, "PATCH")
    return _coverr_source(video)
