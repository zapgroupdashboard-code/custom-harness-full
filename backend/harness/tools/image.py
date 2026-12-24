"""Image generation tool, through OpenRouter's image API."""

from __future__ import annotations

import base64
import os
import re
from contextvars import ContextVar
from pathlib import Path
from typing import Literal

from openrouter import OpenRouter

from backend.harness.config import IMAGE_FOLDER, IMAGE_MODEL, IMAGE_TIMEOUT_SEC
from backend.harness.tools.filesystem import _resolve_path
from backend.harness.tools.registry import tool

# Image types the chat can show. SVG is left out: it can contain scripts.
IMAGE_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
_EXTENSIONS = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}

MAX_INPUT_IMAGES = 4
MAX_INPUT_BYTES = 10 * 1024 * 1024

# Works in every listed image model.
AspectRatio = Literal["1:1", "3:2", "2:3", "4:3", "3:4", "16:9", "9:16", "21:9"]

# The user's choice from Settings, set by AgentSession for each turn.
_image_model: ContextVar[str] = ContextVar("harness_image_model", default=IMAGE_MODEL)


def set_image_model(model: str) -> None:
    _image_model.set(model)


def _reference(path: str) -> dict:
    """A workspace image as the data URL the API expects."""
    target = _resolve_path(path)
    media_type = IMAGE_TYPES.get(target.suffix.lower())
    if media_type is None:
        raise ValueError(f"{path} is not a supported image ({', '.join(IMAGE_TYPES)})")
    data = target.read_bytes()
    if len(data) > MAX_INPUT_BYTES:
        raise ValueError(f"{path} is larger than {MAX_INPUT_BYTES // 1024 // 1024} MB")
    encoded = base64.b64encode(data).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{encoded}"}}


def _save(data: bytes, filename: str, extension: str) -> str:
    """Save under a free name in the images folder. Returns the workspace path."""
    # Split on both slashes, so only the last part is used on any system.
    stem = Path(re.split(r"[\\/]", filename)[-1]).stem
    stem = re.sub(r"[^\w-]+", "-", stem).strip("-_")[:60] or "image"
    folder = _resolve_path(IMAGE_FOLDER)
    folder.mkdir(parents=True, exist_ok=True)
    number = 1
    while True:
        name = f"{stem}{extension}" if number == 1 else f"{stem}-{number}{extension}"
        try:
            with (folder / name).open("xb") as file:  # never overwrites
                file.write(data)
            return f"{IMAGE_FOLDER}/{name}"
        except FileExistsError:
            number += 1


@tool
def generate_image(
    prompt: str,
    filename: str = "image",
    aspect_ratio: AspectRatio = "1:1",
    input_images: list[str] | None = None,
) -> str:
    """Create one image from a description, or edit existing workspace images.

    Use this when the user asks for a picture, illustration, logo, icon,
    photo or an edit of an image. Do NOT use it for charts of real data or
    diagrams that must be exact; write code for those. Each call costs money,
    so make one image unless the user asks for more.

    The image is saved in the workspace and shown to the user automatically.
    The user picks the image model in Settings.

    Args:
        prompt: What the image should show: subject, style, composition,
            colors, and any exact text that must appear in it.
        filename: A short descriptive name without a folder or extension,
            such as "red-panda". An existing file is never overwritten.
        aspect_ratio: Width to height.
        input_images: Workspace paths of images to edit or use as a
            reference, at most 4. Leave out to create from the prompt alone.

    Returns:
        "Created <path>" with the model and cost, or an error.
    """
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        return "[generate_image error] OPENROUTER_API_KEY is not set."
    if input_images and len(input_images) > MAX_INPUT_IMAGES:
        return f"[generate_image error] Use at most {MAX_INPUT_IMAGES} input images."

    model = _image_model.get()
    try:
        references = [_reference(path) for path in input_images or []]
        response = OpenRouter(api_key=api_key).images.generate(
            model=model,
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            input_references=references or None,
            timeout_ms=IMAGE_TIMEOUT_SEC * 1000,
        )
    except Exception as e:
        return f"[generate_image error] {model}: {e}"

    image = response.data[0] if response.data else None
    if image is None or not image.b64_json:
        return f"[generate_image error] {model} returned no image. Try another prompt."
    extension = _EXTENSIONS.get(image.media_type or "image/png")
    if extension is None:
        return f"[generate_image error] {model} returned an unsupported type: {image.media_type}"

    path = _save(base64.b64decode(image.b64_json), filename, extension)
    cost = getattr(response.usage, "cost", None)
    price = f", ${cost:.3f}" if isinstance(cost, (int, float)) else ""
    return f"Created {path} ({model}{price})"
