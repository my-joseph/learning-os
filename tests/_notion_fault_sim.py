"""Stateful fake Notion behind `urllib.request.urlopen`, with commit-then-fail fault injection.

Used by tests/test_notion_write_idempotency.py and by the differential run against PR #458's head
(the scenarios only call APIs that exist in both trees). No network, no real Notion.

Scenarios to model: write commits then the response is lost (retry must not duplicate); a late response arrives
after the state moved on. The Studio counterpart is practice-studio/tests/helpers/lateCommit.ts.
"""

import copy
import io
import json
import urllib.error
from urllib.parse import urlparse


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def para(text: str) -> dict:
    return {"type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": text}}]}}


class FakeNotion:
    """Faults: dicts {"on": (method, endpoint-prefix), "mode": ..., "times": n, "commit_first": k}.

    mode "commit_504" / "commit_reset": the request is applied (all of its children, or the first
    `commit_first`), then Notion answers 504 / the connection resets. "drop_reset": nothing is applied.
    "refused", "timeout", "429" and "409": fail without applying the request. `skip` lets the first
    n matches through."""

    def __init__(self, faults=None):
        self.faults = [dict(f) for f in faults or []]
        self.pages: dict[str, dict] = {}
        self.blocks: dict[str, list[dict]] = {}
        self.log: list[tuple[str, str, int]] = []  # (method, endpoint, n children) for every request
        self._n = 0

    # --- helpers -------------------------------------------------------------------------------
    def new_id(self, prefix="b") -> str:
        self._n += 1
        return f"{prefix}-{self._n}"

    def writes(self, prefix: str = "") -> list[tuple[str, str, int]]:
        return [r for r in self.log if r[0] != "GET" and r[1].startswith(prefix) and not r[1].endswith("/query")]

    def child_patches(self, parent: str) -> list[tuple[str, str, int]]:
        return [r for r in self.log if r[0] == "PATCH" and r[1] == f"blocks/{parent}/children"]

    def texts(self, parent: str) -> list[str]:
        out = []
        for b in self.blocks.get(parent, []):
            body = b.get(b["type"], {})
            out.append("".join(r.get("text", {}).get("content", "") for r in body.get("rich_text", [])))
        return out

    # --- urlopen -------------------------------------------------------------------------------
    def urlopen(self, req, context=None, timeout=None):
        method = req.get_method()
        endpoint = urlparse(req.full_url).path.split("/v1/", 1)[1]
        payload = json.loads(req.data) if req.data else None
        n_children = len((payload or {}).get("children", []))
        self.log.append((method, endpoint, n_children))
        fault = next(
            (
                f
                for f in self.faults
                if f["times"] > 0 and f["on"][0] == method and endpoint.startswith(f["on"][1]) and self._due(f)
            ),
            None,
        )
        if fault:
            fault["times"] -= 1
            mode = fault["mode"]
            if mode in ("429", "409"):
                raise urllib.error.HTTPError(req.full_url, int(mode), mode, {"Retry-After": "0"}, io.BytesIO(b"{}"))
            if mode == "refused":
                raise ConnectionRefusedError("connection refused before send")
            if mode == "timeout":
                raise TimeoutError("request timed out")
            if mode == "drop_reset":
                raise ConnectionResetError("reset before the write reached Notion")
            if mode == "partial_reset":
                self._apply(method, endpoint, payload, limit=fault.get("commit_first", 1))
                raise ConnectionResetError("reset after part of the write landed")
            self._apply(method, endpoint, payload)
            if mode == "commit_504":
                raise urllib.error.HTTPError(req.full_url, 504, "Gateway Timeout", {}, io.BytesIO(b"{}"))
            raise ConnectionResetError("response lost after the write committed")
        return Resp(json.dumps(self._apply(method, endpoint, payload)).encode())

    def _due(self, f) -> bool:
        if f.get("skip", 0) > 0:
            f["skip"] -= 1
            return False
        return True

    # --- routes --------------------------------------------------------------------------------
    def _apply(self, method, endpoint, payload, limit=None):
        endpoint = endpoint.split("?")[0]
        parts = endpoint.split("/")
        if method == "GET" and parts[0] == "blocks" and parts[-1] == "children":
            return {"results": copy.deepcopy(self.blocks.get(parts[1], [])), "has_more": False}
        if method == "PATCH" and parts[0] == "blocks" and parts[-1] == "children":
            lst = self.blocks.setdefault(parts[1], [])
            kids = payload["children"][:limit]
            created = []
            for ch in kids:
                item = copy.deepcopy(ch)
                item["id"] = self.new_id()
                item["has_children"] = bool(ch.get(ch["type"], {}).get("children"))
                created.append(item)
            after = payload.get("after")
            at = len(lst)
            if after:
                at = next(i for i, b in enumerate(lst) if b["id"] == after) + 1
            lst[at:at] = created
            return {"results": copy.deepcopy(created)}
        if method == "PATCH" and parts[0] == "blocks" and len(parts) == 2:
            block = next(b for blocks in self.blocks.values() for b in blocks if b["id"] == parts[1])
            block[block["type"]].update(copy.deepcopy(payload[block["type"]]))
            return copy.deepcopy(block)
        if method == "DELETE" and parts[0] == "blocks":
            for pid, lst in self.blocks.items():
                self.blocks[pid] = [b for b in lst if b["id"] != parts[1]]
            return {"id": parts[1], "archived": True}
        if method == "GET" and parts[0] == "pages":
            if parts[1] not in self.pages:
                raise urllib.error.HTTPError("x", 404, "Not Found", {}, io.BytesIO(b'{"code":"object_not_found"}'))
            return copy.deepcopy(self.pages[parts[1]])
        if method == "PATCH" and parts[0] == "pages":
            self.pages[parts[1]].setdefault("properties", {}).update((payload or {}).get("properties", {}))
            return copy.deepcopy(self.pages[parts[1]])
        if method == "POST" and endpoint == "pages":
            pid = self.new_id("page")
            self.pages[pid] = {"id": pid, "drill": True, "archived": False, "properties": payload["properties"]}
            self.blocks[pid] = []
            return {"id": pid}
        if method == "POST" and endpoint.endswith("/query"):
            drill_id = payload["filter"]["rich_text"]["equals"]
            rows = [
                p
                for p in self.pages.values()
                if p.get("drill")
                and p["properties"].get("Drill ID", {}).get("rich_text", [{}])[0].get("text", {}).get("content")
                == drill_id
            ]
            start = int(payload.get("start_cursor", 0))
            end = start + 2
            return {"results": copy.deepcopy(rows[start:end]), "has_more": end < len(rows), "next_cursor": str(end)}
        return {}

    def install(self, monkeypatch, client_module):
        monkeypatch.setattr(client_module.urllib.request, "urlopen", self.urlopen)
        monkeypatch.setattr(client_module.time, "sleep", lambda s: None)
        return self


# --- scenarios: each returns plain counts so the same code runs against #458's head ------------------


def _seed(fake: FakeNotion, parent: str, n_old: int = 2) -> list[str]:
    fake.blocks[parent] = [dict(para(f"old {i}"), id=fake.new_id("old")) for i in range(n_old)]
    return [b["id"] for b in fake.blocks[parent]]


def scenario_append(client_module, fault_mode: str | None, committed_first: int = 0, n_new: int = 3) -> dict:
    """Append `n_new` blocks to a page that already has two blocks, with one injected fault."""
    faults = []
    if fault_mode:
        f = {"on": ("PATCH", "blocks/page-A/children"), "mode": fault_mode, "times": 1}
        if committed_first:
            f["commit_first"] = committed_first
        faults.append(f)
    fake = FakeNotion(faults)
    _seed(fake, "page-A")
    new = [para(f"new {i}") for i in range(n_new)]
    mp = _MP()
    try:
        fake.install(mp, client_module)
        client_module.append_blocks("page-A", new, "tok")
    finally:
        mp.undo()
    return {
        "child_writes": len(fake.child_patches("page-A")),
        "blocks_sent": sum(r[2] for r in fake.child_patches("page-A")),
        "final": fake.texts("page-A"),
    }


def scenario_mistake_log(client_module, unit_page_module, fault_mode: str | None) -> dict:
    fake = FakeNotion(
        [{"on": ("PATCH", "blocks/unit-1/children"), "mode": fault_mode, "times": 1}] if fault_mode else []
    )
    fake.blocks["unit-1"] = [
        {"id": "h6", "type": "heading_2", "heading_2": {"rich_text": [{"plain_text": "6. Mistake Log"}]}},
        dict(para("older entry"), id="e0"),
    ]
    mp = _MP()
    try:
        fake.install(mp, client_module)
        unit_page_module.insert_after("unit-1", "e0", [para("[2026-12-01] DRL-X entry")], "tok")
    finally:
        mp.undo()
    return {
        "child_writes": len(fake.child_patches("unit-1")),
        "entries": fake.texts("unit-1").count("[2026-12-01] DRL-X entry"),
    }


class _MP:
    """Tiny monkeypatch stand-in so scenarios also run from a plain script."""

    def __init__(self):
        self._undo = []

    def setattr(self, target, name, value):
        self._undo.append((target, name, getattr(target, name)))
        setattr(target, name, value)

    def undo(self):
        for target, name, old in reversed(self._undo):
            setattr(target, name, old)


def scenario_trashed_retry(client_module, drill_sync_module, unit_page_module, workdir, trash: str) -> dict:
    """Retry a partial sync whose saved drill page was trashed ("archived", "in_trash") or deleted ("gone")."""
    import os

    workdir = str(workdir)
    os.makedirs(workdir, exist_ok=True)
    with open(os.path.join(workdir, "id_map.json"), "w", encoding="utf-8") as f:
        json.dump({"DRILLS_DB": {"id": "db-1"}, "MTH-T02-C01-U01": {"id": "u-1", "title": "Complex"}}, f)
    fake = FakeNotion()
    fake.blocks["u-1"] = []
    fake.pages["u-1"] = {"id": "u-1", "properties": {}}
    if trash != "gone":
        fake.pages["old-page"] = {
            "id": "old-page",
            "drill": True,
            "archived": trash == "archived",
            "in_trash": trash == "in_trash",
            "properties": {},
        }
    fake.blocks["old-page"] = []
    doc = {
        "drillId": "DRL-MTH-T02-C01-U01-99",
        "unitCode": "MTH-T02-C01-U01",
        "chapterCode": "MTH-T02-C01",
        "topicCode": "MTH-T02",
        "problems": [
            {
                "id": "Q01",
                "levelLabel": "Level 1 - Foundation",
                "category": "Core Skill",
                "prompt": "Evaluate $3i^2 + 10$.",
                "steps": [{"latex": "i^2 = -1", "explain": "Use the definition of i."}],
            }
        ],
    }
    retry = {"drillPageId": "old-page", "failedSteps": ["pageContent"], "cleanupBlockIds": []}
    mp = _MP()
    old_cwd = os.getcwd()
    old_env = {k: os.environ.get(k) for k in ("DRILLS_DATA_DIR", "PROGRESS_DIR", "NOTION_DRY_RUN")}
    try:
        os.chdir(workdir)
        os.environ["DRILLS_DATA_DIR"] = workdir
        os.environ["PROGRESS_DIR"] = os.path.join(workdir, "progress")
        os.environ.pop("NOTION_DRY_RUN", None)
        mp.setattr(drill_sync_module, "load_env", lambda: {"NOTION_TOKEN": "tok"})
        fake.install(mp, client_module)
        res = drill_sync_module.sync_drill_to_notion(doc, save_local=False, content_only=True, retry=retry)
    finally:
        mp.undo()
        os.chdir(old_cwd)
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return {
        "ok": bool(res.get("ok")),
        "partial": bool(res.get("partial")),
        "page_id": res.get("drillPageId"),
        "writes_to_old_page": len([r for r in fake.writes() if "old-page" in r[1]]),
        "blocks_on_page": len(fake.blocks.get(res.get("drillPageId") or "", [])),
        "pages_created": sum(1 for r in fake.log if r[:2] == ("POST", "pages")),
    }
