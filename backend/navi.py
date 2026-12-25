"""Navi saved chat over the owner's Tailscale connection."""
import asyncio
import json
import os
import re
import time
from http.client import HTTPException as ProtocolError, HTTPSConnection
from pathlib import Path
from uuid import uuid4

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request

from . import navi_plan, navi_preview, navi_style, project_media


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


async def suggest(project: Path, body: dict, request: Request) -> dict:
    host = configured_host()
    idea, preview = body.get("prompt"), body.get("includePreview", True)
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
    style = await run_in_threadpool(navi_style.preferences, project)

    async def ask(sequence, cover_id, images, before=None):
        metrics = await run_in_threadpool(navi_preview.measurements, images, before) if images else None
        data = {"prompt": navi_plan.prompt_for(idea.strip(), sequence, cover_id, single, preview,
                                               style=style, review=bool(before), metrics=metrics)}
        if images:
            data["image"] = await run_in_threadpool(navi_preview.sheet, images, single, before)
        if await request.is_disconnected():
            raise HTTPException(499, "Cancelled before sending.")
        reply = await saved_reply(host, data, request)
        return navi_plan.parse_reply(reply, sequence, cover_id, single, review=bool(before))

    try:
        original = await navi_preview.frames(project, items, single, request) if preview else None
    except (OSError, ValueError) as error:
        raise HTTPException(422, "Could not prepare the preview. Try again without it.") from error
    plan = await ask(items, cover, original)
    if not preview or (not plan["changes"] and plan["order"] == [item["id"] for item in items]
                       and plan["coverItemId"] == cover):
        return plan
    try:
        proposed = navi_plan.proposed_items(items, plan)
        rendered = await navi_preview.frames(project, proposed, single, request, original)
        corrections = await ask(proposed, plan["coverItemId"], rendered, original)
        reviewed = navi_plan.reviewed_plan(items, plan, proposed, corrections)
        final = await navi_preview.frames(project, navi_plan.proposed_items(items, reviewed), single, request, rendered)
        reviewed["comparisons"] = await run_in_threadpool(navi_preview.comparison, original, final)
        return reviewed
    except (HTTPException, OSError, ValueError) as error:
        if isinstance(error, HTTPException) and error.status_code == 499:
            raise
        # Preserve the validated first suggestion if the second turn was busy or malformed.
        return {**plan, "reviewStatus": "unavailable"}
