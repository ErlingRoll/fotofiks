"""Navi saved chat over the owner's Tailscale connection."""
import asyncio
import json
import math
import os
import re
import time
from base64 import b64encode
from http.client import HTTPException as ProtocolError, HTTPSConnection
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageDraw
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request

from . import navi_plan, project_media


def configured_host() -> str:
    url = os.getenv("FOTOFIX_NAVI_URL")
    if url is None:
        try:
            url = (Path.home() / ".config/fotofiks/navi-url").read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            url = ""
    match = re.fullmatch(r"https://([a-z0-9-]+\.[a-z0-9-]+\.ts\.net(?::[0-9]{1,5})?)/?", url.strip(), re.I)
    if not match or not 0 < int(match[1].partition(":")[2] or 443) <= 65535:
        raise HTTPException(503, "Set FOTOFIX_NAVI_URL to Navi’s HTTPS Tailscale address and restart Fotofiks.")
    return match[1]


def exchange(host: str, path: str, data: dict | None = None) -> dict:
    # Use only the configured host, with normal TLS verification and no forwarding or redirects.
    connection = HTTPSConnection(host, timeout=10)
    try:
        body = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
        connection.request("POST" if body else "GET", path, body=body,
                           headers={"Origin": f"https://{host}", "Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status == 409:
            raise HTTPException(409, "Navi is busy. Wait for the current reply to finish and try again.")
        if response.status == 403:
            raise HTTPException(503, "Connect to Tailscale with the account that owns Navi.")
        if response.status == 400 and data and "image" in data:
            raise HTTPException(400, "Navi declined this request. Try again without previews.")
        if response.status not in (200, 202):
            raise HTTPException(502, "Navi could not complete the request. Check saved chat before retrying.")
        result = json.loads(response.read(512 * 1024))
        if not isinstance(result, dict) or "error" in result or result.get("history_cleared"):
            raise ValueError
        return result
    except (OSError, ProtocolError) as error:
        raise HTTPException(503, "Lost contact with Navi. Check Tailscale and saved chat before retrying.") from error
    except (ValueError, RecursionError) as error:
        raise HTTPException(502, "Navi’s reply is unavailable. Check saved chat before retrying.") from error
    finally:
        connection.close()


async def saved_reply(host: str, data: dict, request: Request) -> str:
    request_id = str(uuid4())
    data.update(id=request_id, full_access=False, image_generation=False, use_device_worker=False)
    receipt = await run_in_threadpool(exchange, host, "/api/chat", data)
    if receipt.get("id") != request_id:
        raise HTTPException(502, "Navi did not confirm the request. Check saved chat before retrying.")
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if await request.is_disconnected():
            raise HTTPException(499, "Stopped waiting for Navi.")
        result = await run_in_threadpool(exchange, host, "/api/native/reply/" + request_id)
        if "activity" not in result:
            if isinstance(result.get("reply"), str):
                return result["reply"]
            raise HTTPException(502, "Navi did not return a text reply.")
        await asyncio.sleep(1)
    raise HTTPException(504, "Navi is still working. Check saved chat before retrying.")


def render_preview(project: Path, item: dict, single: bool) -> Image.Image:
    data, _ = project_media.render_draft(project, item, item["adjustments"], item.get("overlay"))
    with Image.open(BytesIO(data)) as image:
        image.thumbnail((960, 960) if single else (192, 156))
        flattened = Image.new("RGB", image.size, "#181720")
        flattened.paste(image, mask=image.getchannel("A") if "A" in image.getbands() else None)
        return flattened


async def attachment(project: Path, items: list[dict], single: bool, request: Request) -> dict:
    if single:
        preview = await run_in_threadpool(render_preview, project, items[0], True)
    else:
        if len(items) > 100:
            raise HTTPException(400, "Preview sheets hold up to 100 items. Ask again without previews.")
        columns = math.ceil(math.sqrt(len(items)))
        preview = Image.new("RGB", (columns * 200, math.ceil(len(items) / columns) * 188), "#181720")
        draw = ImageDraw.Draw(preview)
        for i, item in enumerate(items):
            if await request.is_disconnected():
                raise HTTPException(499, "Cancelled before sending.")
            with await run_in_threadpool(render_preview, project, item, False) as thumb:
                x, y = (i % columns) * 200, (i // columns) * 188
                preview.paste(thumb, (x + (200 - thumb.width) // 2, y + (160 - thumb.height) // 2))
                draw.text((x + 100, y + 172), str(i + 1), fill="white", anchor="mm", font_size=18)
    output = BytesIO()
    with preview:
        preview.save(output, "JPEG", quality=85)
    return {"name": "preview.jpg", "data": b64encode(output.getvalue()).decode("ascii")}


async def suggest(project: Path, body: dict, request: Request) -> dict:
    host = configured_host()
    idea, preview = body.get("prompt"), body.get("includePreview", False)
    if (not isinstance(idea, str) or not 1 <= len(idea.strip()) <= 2000
            or re.search(r"[\ud800-\udfff]", idea) or type(preview) is not bool):
        raise HTTPException(400, "Describe your idea in up to 2,000 characters.")
    single = "itemId" in body
    if single:
        if not isinstance(body["itemId"], str):
            raise HTTPException(400, "Select a project item.")
        item = await run_in_threadpool(project_media.get_item, project, body["itemId"])
        item.update(navi_plan.validate_edit(item, body.get("draft")))
        items, cover = [item], None
    else:
        items, cover = await run_in_threadpool(project_media.album_contents, project)
        if not items or body.get("items") != items or body.get("coverItemId") != cover:
            raise HTTPException(409, navi_plan.STALE)
    data = {"prompt": navi_plan.prompt_for(idea.strip(), items, cover, single, preview)}
    if preview:
        try:
            data["image"] = await attachment(project, items, single, request)
        except (OSError, ValueError) as error:
            raise HTTPException(422, "Could not prepare the preview. Try again without it.") from error
    if await request.is_disconnected():
        raise HTTPException(499, "Cancelled before sending.")
    reply = await saved_reply(host, data, request)
    return navi_plan.parse_reply(reply, items, cover, single)
