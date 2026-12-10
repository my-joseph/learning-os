"""Figures on Notion pages: render a MathFigure spec to SVG and upload it as a native Notion image.

A page spec block (`notion_sync.unit_page`) of type `figure` names a builder from `math_engine.figure_builder`
and its arguments, or gives a ready figure spec:

    {"type": "figure", "fn": "build_function_graph_figure",
     "args": {"expr": "(x-1)^2 - 4", "x_min": -2, "x_max": 4, "mark_x": "1", "mark_labels": "vertex"},
     "caption": "The vertex is the lowest point."}
    {"type": "figure", "figure": {"kind": "cartesian_graph", ...}}

Upload uses the Notion File Upload API (`POST /v1/file_uploads`, then multipart `send`), TLS verified through
`notion_sync.client.SSL_CTX`.
"""

from __future__ import annotations

import json
import re
import urllib.request
import uuid
from collections.abc import Callable

from math_engine import figure_builder
from math_engine.figure_svg import figure_to_svg
from notion_sync.blocks import parse_rt
from notion_sync.client import NOTION_VERSION, SSL_CTX, notion_request, remaining_sync_seconds

Uploader = Callable[[str, str], str]  # (svg, filename) -> file_upload id


def figure_from_spec(item: dict) -> dict:
    """The MathFigure spec for a page-spec `figure` block; raises ValueError when it cannot be built."""
    if isinstance(item.get("figure"), dict):
        fig = dict(item["figure"])
    else:
        name = str(item.get("fn", ""))
        fn = getattr(figure_builder, name, None) if name.startswith("build_") else None
        if fn is None:
            raise ValueError(
                f"figure block needs 'fn' (a build_* function in math_engine.figure_builder) or 'figure'; got {name!r}"
            )
        try:
            fig = fn(**(item.get("args") or {}))
        except TypeError as exc:
            raise ValueError(f"{name}: {exc}") from exc
    if item.get("title"):
        fig["title"] = item["title"]
    if item.get("note"):
        fig["note"] = item["note"]
    if fig.get("kind") not in ("geometry_2d", "cartesian_graph"):
        raise ValueError(f"figure kind must be geometry_2d or cartesian_graph, got {fig.get('kind')!r}")
    return fig


def upload_svg(svg: str, filename: str, token: str) -> str:
    """Upload an SVG with the File Upload API; returns the file_upload id to attach in an image block."""
    created = notion_request(
        "POST", "file_uploads", token, {"mode": "single_part", "filename": filename, "content_type": "image/svg+xml"}
    )
    boundary = uuid.uuid4().hex
    body = (
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: image/svg+xml\r\n\r\n"
        ).encode()
        + svg.encode("utf-8")
        + f"\r\n--{boundary}--\r\n".encode()
    )
    req = urllib.request.Request(
        created.get("upload_url") or f"https://api.notion.com/v1/file_uploads/{created['id']}/send",
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
    )
    remaining = remaining_sync_seconds()
    if remaining is not None and remaining <= 0:
        raise TimeoutError("Notion sync deadline exceeded")
    timeout = min(60.0, remaining) if remaining is not None else 60.0
    with urllib.request.urlopen(req, context=SSL_CTX, timeout=timeout) as resp:
        status = json.loads(resp.read().decode("utf-8")).get("status")
    if status != "uploaded":
        raise RuntimeError(f"Notion file upload {created['id']} ended as {status!r}")
    return created["id"]


def caption_rich_text(caption: str, id_map: dict) -> list[dict]:
    """Caption as Notion rich text with the page-text syntax: `$math$` becomes an inline equation,
    `[[CODE]]` a page mention, `**bold**` bold (a plain-text caption would show LaTeX or `sqrt(...)` raw)."""
    check_plain_math(caption, "caption")
    return parse_rt(caption[:1900], id_map)


def image_block(upload_id: str, caption: str = "", id_map: dict | None = None) -> dict:
    block = {"object": "block", "type": "image", "image": {"type": "file_upload", "file_upload": {"id": upload_id}}}
    if caption:
        block["image"]["caption"] = caption_rich_text(caption, id_map or {})
    return block


# Math written as plain text outside `$...$`: `sqrt(x + 2)`, `x^2`, `\frac`, `\sqrt`.
_PLAIN_MATH = re.compile(r"\bsqrt\(|\bcbrt\(|[A-Za-z0-9)\]]\^[A-Za-z0-9({]|\\(?:frac|sqrt|cdot|le|ge|infty|pi|Delta)\b")


def check_plain_math(text: str, where: str = "text") -> None:
    """Refuse math outside `$...$`, so it renders as an equation on Notion instead of `sqrt(x + 2)`."""
    outside = re.sub(r"(?<!\\)\$(?:\\\$|[^$])+?(?<!\\)\$|`[^`]*`", " ", str(text or ""))
    m = _PLAIN_MATH.search(outside)
    if m:
        raise ValueError(
            f"{where}: math written as plain text near {outside[max(0, m.start() - 15) : m.end() + 15]!r}; "
            "wrap it in $...$ (e.g. $\\sqrt{x+2}$, $x^2$) so Notion renders it"
        )


# The Notion API has no image alignment, so a figure is centred by sitting in the middle column of a
# 3-column layout (rules/03 §5). `width_ratio` values must sum to 1; a column needs at least one child.
CENTRE_RATIOS = (0.2, 0.6, 0.2)
WRAPPER_TYPES = ("column_list", "column")


def centred_figure(image: dict) -> dict:
    """Wrap an image block in a 3-column layout (side 0.2 | image 0.6 | side 0.2) so it shows centred."""

    def column(ratio: float, child: dict) -> dict:
        return {"object": "block", "type": "column", "column": {"width_ratio": ratio, "children": [child]}}

    empty = {"object": "block", "type": "paragraph", "paragraph": {"rich_text": []}}
    left, middle, right = CENTRE_RATIOS
    return {
        "object": "block",
        "type": "column_list",
        "column_list": {"children": [column(left, dict(empty)), column(middle, image), column(right, dict(empty))]},
    }


def _is_empty_paragraph(block: dict) -> bool:
    if block.get("type") != "paragraph":
        return False
    rich = (block.get("paragraph") or {}).get("rich_text") or []
    return not "".join(r.get("plain_text") or (r.get("text") or {}).get("content", "") for r in rich).strip()


def centred_figure_image(block: dict, children_of: Callable[[dict], list[dict]]) -> dict | None:
    """The image of `block` when it is exactly OUR centring wrapper (`centred_figure`): a column_list of three
    columns with ratios 0.2 / 0.6 / 0.2, one empty paragraph in each side column and one image in the middle.
    Any other column_list (the learner's, or hand-made) returns None, so it is never opened or counted."""
    if block.get("type") != "column_list":
        return None
    columns = children_of(block) or []
    if len(columns) != 3 or any(c.get("type") != "column" for c in columns):
        return None
    ratios = [(c.get("column") or {}).get("width_ratio") for c in columns]
    # A read-back may leave `width_ratio` out: then the structure below decides. A ratio that is present must match.
    if any(
        r is not None and (not isinstance(r, (int, float)) or abs(r - want) > 1e-3)
        for r, want in zip(ratios, CENTRE_RATIOS)
    ):
        return None
    left, middle, right = (children_of(c) or [] for c in columns)
    if not (len(left) == len(right) == len(middle) == 1):
        return None
    if not (_is_empty_paragraph(left[0]) and _is_empty_paragraph(right[0]) and middle[0].get("type") == "image"):
        return None
    return middle[0]


def images_in_order(blocks: list[dict], children_of: Callable[[dict], list[dict]]) -> list[tuple[int, dict]]:
    """The page's images in document order as `(top-level index, image block)`: bare top-level images and the
    image inside our centring wrapper (`centred_figure_image`). Images in toggles, lists or other layouts are
    not listed, so `--recaption N` and the page audit number the same images."""
    found: list[tuple[int, dict]] = []
    for index, b in enumerate(blocks):
        if b.get("type") == "image":
            found.append((index, b))
        elif b.get("type") == "column_list":
            image = centred_figure_image(b, children_of)
            if image is not None:
                found.append((index, image))
    return found


def figure_block(
    item: dict, uploader: Uploader, name: str = "figure", id_map: dict | None = None, centre: bool = True
) -> dict:
    """Build, render and upload one figure; returns the Notion block: the image in a centring wrapper, or the
    bare image block with `centre=False` (inside a toggle or list item the wrapper would nest too deep)."""
    caption = item.get("caption", "")
    check_plain_math(caption, "figure caption")  # before uploading anything
    svg = figure_to_svg(figure_from_spec(item))
    image = image_block(uploader(svg, f"{name}.svg"), caption, id_map)
    return centred_figure(image) if centre else image


def dry_run_uploader(svg: str, filename: str) -> str:
    """Stand-in for --dry-run: the figure is built and rendered, nothing is sent."""
    return "dry-run-" + filename
