"""Navi saved chat over the owner's Tailscale connection."""
import asyncio
import json
import os
import re
import time
from base64 import b64encode
from dataclasses import dataclass
from http.client import HTTPException as ProtocolError, HTTPSConnection
from pathlib import Path
from uuid import uuid4

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request

from . import navi_plan, navi_preview, navi_style, project_media
from .navi_progress import Journal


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


NAMED_THREAD = re.compile(r"navi-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")


class TemporaryError(HTTPException):
    """The server may have accepted the message even when the response was lost."""


@dataclass
class ProjectChat:
    host: str
    project: Path
    journal: Journal | None = None
    thread: str = ""

    def creation(self):
        path = self.project / "project.json"
        name = json.loads(path.read_text(encoding="utf-8"))["name"] if path.is_file() else "Album " + self.project.name[:8]
        title = "Fotofiks · " + " ".join(name.split())
        return {"create": "navi", "project_id": self.project.name, "name": title[:80].strip()}


def project_request(data: dict) -> bool:
    fields = data.keys()
    if fields == {"create", "project_id", "name"}:
        project_id = data["project_id"]
        return (data["create"] == "navi" and isinstance(project_id, str)
                and re.fullmatch(r"[a-f0-9]{32}", project_id) is not None)
    thread = data.get("thread")
    if not isinstance(thread, str) or not NAMED_THREAD.fullmatch(thread):
        return False
    required = {"thread", "prompt", "message_id"}
    return fields == {"thread", "lookup_message_id"} or required <= fields <= required | {"file", "image"}


def exchange(host: str, data: dict) -> dict:
    # Keep the destination fixed even for retries and recovery. Never follow redirects.
    if not project_request(data):
        raise HTTPException(400, "Fotofiks can only use a named Navi project chat.")
    connection = HTTPSConnection(host, timeout=30 if "message_id" in data else 10)
    try:
        body = json.dumps(data, ensure_ascii=False).encode()
        connection.request("POST", "/api/codex-chats", body=body,
                           headers={"Origin": f"https://{host}", "Content-Type": "application/json"})
        response = connection.getresponse()
        if (response.status in (408, 429) or response.status >= 500
                or response.status == 409 and "message_id" in data):
            raise TemporaryError(503, "Navi is busy or unreachable. Check the project chat and try again.")
        if response.status in (401, 403):
            raise HTTPException(503, "Connect to Tailscale with the account that owns Navi.")
        if response.status != 200:
            if "create" in data:
                raise HTTPException(409, "Cannot open the project chat. Check that Navi is updated and the chat is active.")
            raise HTTPException(400, "Navi declined the request. Check the project chat and any attached file.")
        result = json.loads(response.read(512 * 1024))
        if not isinstance(result, dict) or "error" in result or result.get("history_cleared"):
            raise ValueError
        return result
    except (OSError, ProtocolError) as error:
        raise TemporaryError(503, "Lost contact with Navi. Check Tailscale and the project chat.") from error
    except (ValueError, RecursionError) as error:
        raise TemporaryError(502, "Navi’s reply is unavailable. Check the project chat.") from error
    finally:
        connection.close()


async def connected(request):
    if await request.is_disconnected():
        raise HTTPException(499, "Stopped waiting for Navi.")


async def saved_reply(chat: ProjectChat, data: dict, request) -> str:
    # Persist the receipt *before* the first upload. Resume by looking up that same ID.
    journal = chat.journal
    if journal:
        message, lookup, reply = journal.receipt(data)
        if reply is not None:
            return reply
    else:
        message, lookup = str(uuid4()), False
    deadline = time.monotonic() + 300
    failures = 0
    while time.monotonic() < deadline:
        await connected(request)
        try:
            if not chat.thread:
                result = await run_in_threadpool(exchange, chat.host, chat.creation())
                thread = result.get("thread")
                if not isinstance(thread, str) or not NAMED_THREAD.fullmatch(thread):
                    raise HTTPException(502, "Navi did not confirm a separate project chat.")
                if journal:
                    journal.bind(thread)
                chat.thread = thread
                continue
            if lookup:
                result = await run_in_threadpool(exchange, chat.host,
                                                {"thread": chat.thread, "lookup_message_id": message})
                state = result.get("state")
                if state == "running":
                    await asyncio.sleep(2)
                    continue
                if state == "missing":
                    lookup = False
                    continue
                if state != "done":
                    raise HTTPException(502, "Navi could not confirm this turn. Check the project chat before starting over.")
            else:
                lookup = True
                result = await run_in_threadpool(exchange, chat.host,
                                                dict(data, thread=chat.thread, message_id=message))
                if result.get("saved") is not True:
                    raise TemporaryError(502, "Navi could not confirm a saved reply.")
            if not isinstance(result.get("reply"), str):
                raise HTTPException(502, "Navi did not return a text reply.")
            if journal:
                journal.complete(message, result["reply"])
                request.saved += 1
                request.save()
            return result["reply"]
        except TemporaryError:
            if failures >= 3:
                raise
            for _ in range(2 ** failures):
                await asyncio.sleep(1)
                await connected(request)
            failures += 1
    raise HTTPException(504, "Navi may still be working. Check the project chat before retrying.")


def brief_file(value):
    if isinstance(value, dict):
        name, text = value.get("name"), value.get("text")
        if (isinstance(name, str) and 0 < len(name) <= 255 and name.isprintable()
                and "/" not in name and "\\" not in name
                and Path(name).suffix.lower() in (".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml")
                and isinstance(text, str) and text.strip() and len(text) <= 16000
                and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]", text)):
            return {"name": name, "data": b64encode(text.encode()).decode()}
    raise HTTPException(400, "Attach a nonempty UTF-8 text, Markdown, CSV, TSV, JSON, JSONL or YAML file.")


async def suggest(project: Path, body: dict, request: Request) -> dict:
    chat = ProjectChat(configured_host(), project)
    attachment = brief_file(body["file"]) if "file" in body else None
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
        if attachment:
            # Reserve space for both host attachment markers and filenames.
            if len(data["prompt"]) + len(body["file"]["text"]) + len(attachment["name"]) + 100 > 16000:
                raise HTTPException(400, "Shorten the attached file or request to fit Navi’s message limit.")
            data["file"] = attachment
        await connected(request)
        reply = await saved_reply(chat, data, request)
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
