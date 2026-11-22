"""Regenerate public relay schemas from the worker's single typed vocabulary."""

import json
from pathlib import Path
from grokbot_davinci.edits import Preparation, Plan

plan = Plan.model_json_schema()
definitions = plan.pop("$defs")
definitions["Plan"] = plan
execution = {
    "type": "object",
    "additionalProperties": False,
    "required": ["plan", "confirmation"],
    "properties": {
        "plan": {"$ref": "#/$defs/Plan"},
        "confirmation": {"type": "string", "maxLength": 80},
    },
    "$defs": definitions,
}
# Hand-written (clean for MCP clients) but parity-tested against protocol.Inspection.
BIN_NAME = {
    "type": "string",
    "minLength": 1,
    "maxLength": 128,
    "pattern": r"^[^/\\\x00-\x1f]+$",
}
inspection = {
    "type": "object",
    "additionalProperties": False,
    "required": ["domain"],
    "properties": {
        "domain": {
            "enum": [
                "capabilities",
                "inventory",
                "audio",
                "fusion",
                "render",
                "bins",
                "api_probe",
                "effects",
                "item",
                "grade",
                "frame",
                "thumbnails",
            ]
        },
        "clip_id": {"type": "string", "pattern": "^[A-Za-z0-9_:-]{1,128}$"},
        "track_type": {"enum": ["video", "audio"]},
        "track_index": {"type": "integer", "minimum": 1, "maximum": 128},
        "offset": {"type": "integer", "minimum": 0, "maximum": 1000000},
        "limit": {"type": "integer", "minimum": 1, "maximum": 200},
        "media_offset": {"type": "integer", "minimum": 0, "maximum": 1000000},
        "media_limit": {"type": "integer", "minimum": 1, "maximum": 200},
        "bin_path": {"type": "array", "maxItems": 8, "items": BIN_NAME},
        "frame": {"type": "integer", "minimum": 0, "maximum": 100000000},
        "frames": {
            "type": "array",
            "minItems": 1,
            "maxItems": 16,
            "items": {"type": "integer", "minimum": 0, "maximum": 100000000},
        },
        "max_dimension": {"type": "integer", "minimum": 64, "maximum": 1920},
        "quality": {"type": "integer", "minimum": 1, "maximum": 100},
        "roi": {
            "type": "array",
            "minItems": 4,
            "maxItems": 4,
            "items": {"type": "number", "minimum": 0, "maximum": 1},
        },
        "media_type": {"enum": ["video", "audio"]},
        "query": {"type": "string", "minLength": 1, "maxLength": 64},
    },
    "dependencies": {
        "track_type": ["track_index"],
        "track_index": ["track_type"],
    },
}
path = Path(__file__).resolve().parents[1] / "neon-relay/src/schemas.json"
path.write_text(
    json.dumps(
        {
            "preparation": Preparation.model_json_schema(),
            "execution": execution,
            "inspection": inspection,
        },
        indent=2,
    )
    + "\n"
)
