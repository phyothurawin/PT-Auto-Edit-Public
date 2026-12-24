"""OCR.space word locations for one user-selected review frame."""
import io
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request
from uuid import uuid4

from PIL import Image, ImageDraw, ImageFont

sys.path.append(str(Path(__file__).resolve().parents[1] / "edit-tool"))
import credential_env

ENDPOINT = "https://api.ocr.space/parse/image"


def key():
    return credential_env.values().get("OCR_SPACE_API_KEY") or os.getenv("OCR_SPACE_API_KEY", "")


def image_bytes(image):
    for quality in (86, 74, 60, 45):
        stream = io.BytesIO()
        image.save(stream, format="JPEG", quality=quality)
        if stream.tell() < 1_000_000:
            return stream.getvalue()
    raise ValueError("This frame exceeds the free OCR.space upload limit. Switch to local OCR.")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("OCR.space redirected the request. No key was forwarded.")


def recognize(image, token):
    boundary = "pt-" + uuid4().hex
    fields = {"language": "eng", "isOverlayRequired": "true", "OCREngine": "2", "detectOrientation": "false"}
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        for name, value in fields.items()
    ]
    parts.extend([
        (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="frame.jpg"\r\n'
         'Content-Type: image/jpeg\r\n\r\n').encode(),
        image_bytes(image),
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    headers = {"apikey": token, "Content-Type": "multipart/form-data; boundary=" + boundary}
    request = urllib.request.Request(ENDPOINT, data=b"".join(parts), headers=headers)
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=20) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        advice = {
            401: "Check the API key.",
            403: "Check the API key or plan limits.",
            429: "The request limit was reached. Resume later or use local OCR.",
        }
        raise ValueError(f"OCR.space returned HTTP {exc.code}. " + advice.get(exc.code, "Retry later or use local OCR.")) from None
    except (OSError, ValueError):
        raise ValueError("Could not read a response from OCR.space. Check connectivity or choose local OCR.") from None
    return overlay(data)


def overlay(data):
    if not isinstance(data, dict) or str(data.get("OCRExitCode")) != "1" or data.get("IsErroredOnProcessing"):
        raise ValueError("OCR.space did not complete the request. Check the key, quota and upload size.")
    pages = data.get("ParsedResults")
    if not isinstance(pages, list) or len(pages) != 1 or not isinstance(pages[0], dict):
        raise ValueError("OCR.space returned an incomplete result.")
    page = pages[0]
    lines = (page.get("TextOverlay") or {}).get("Lines")
    if (str(page.get("FileParseExitCode")) != "1" or not isinstance(lines, list)
            or (str(page.get("ParsedText") or "").strip() and not lines)):
        raise ValueError("OCR.space returned no usable word positions.")
    try:
        return [
            [dict(text=w["WordText"], left=int(w["Left"]), top=int(w["Top"]),
                  width=int(w["Width"]), height=int(w["Height"])) for w in line["Words"]]
            for line in lines
        ]
    except (KeyError, TypeError, ValueError):
        raise ValueError("OCR.space returned incomplete word positions. Retry or switch to local OCR.") from None


def test_key(token):
    image = Image.new("L", (480, 100), 255)
    ImageDraw.Draw(image).text((18, 22), "example.com", font=ImageFont.load_default(size=45), fill=0)
    rows = recognize(image, token)
    if "example.com" not in "".join(w["text"] for row in rows for w in row).lower():
        raise ValueError("OCR.space answered, but the test address was not recognized.")
    return "Connected. OCR.space found the test address and its position."
