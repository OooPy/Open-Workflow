from __future__ import annotations

import json

from scripts.ai_image_workflow import main


def test_validate_command_outputs_machine_readable_json(config_factory, capsys) -> None:
    config_path = config_factory(count=1, with_reference=False)
    assert main(["validate", "--config", str(config_path)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["prompt_count"] == 1
