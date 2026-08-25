from __future__ import annotations

from pathlib import Path
import sys
from typing import Callable

from PIL import Image
import pytest
import yaml


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "src"))


def make_image(path: Path, color: tuple[int, int, int] = (20, 80, 160)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), color).save(path, format="PNG")
    return path


@pytest.fixture
def config_factory(tmp_path: Path) -> Callable[..., Path]:
    def factory(
        *,
        task_id: str = "unit-test-task",
        mode: str = "manual_web",
        count: int = 2,
        with_reference: bool = True,
    ) -> Path:
        reference_entries: list[dict[str, str]] = []
        if with_reference:
            make_image(tmp_path / "references" / "front.png")
            reference_entries.append(
                {"path": "references/front.png", "role": "front identity and color"}
            )
        payload = {
            "version": 1,
            "task": {
                "id": task_id,
                "mode": mode,
                "output_root": "runs",
                "prompt_language": "en",
            },
            "product": {
                "category": "fictional blue object",
                "summary": "A synthetic object used only in tests.",
                "immutable_facts": [
                    "One blue rectangular body.",
                    "One centered silver clasp.",
                ],
                "forbidden_changes": ["Do not change the color or clasp."],
            },
            "references": {
                "require_identity": with_reference,
                "identity": reference_entries,
            },
            "shots": [
                {
                    "id": "hero-shot",
                    "role": "studio hero",
                    "count": count,
                    "aspect_ratio": "1:1",
                    "scene": "Warm white studio.",
                    "composition": "Centered three-quarter view.",
                    "lighting": "Soft key light.",
                    "instructions": ["Keep the full silhouette visible."],
                }
            ],
            "prompt_rules": {
                "positive": ["Photorealistic."],
                "negative": ["No text or watermark."],
            },
            "qc": {"aspect_ratio_tolerance": 0.01},
            "api": {
                "model": "gpt-image-2",
                "quality": "high",
                "output_format": "png",
                "size_by_aspect_ratio": {"1:1": "1024x1024"},
            },
        }
        path = tmp_path / "workflow.yaml"
        path.write_text(
            yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        return path

    return factory
