"""Typed, finite edit vocabulary. No property/method/code passthrough."""

import rfc8785
import hashlib
import uuid
from typing import Annotated, Literal
from pydantic import Field, TypeAdapter, model_validator
from .protocol import StrictModel

Name = Annotated[str, Field(min_length=1, max_length=128)]
Identifier = Annotated[
    str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_:-]+$")
]
Frame = Annotated[int, Field(ge=0, le=100000000)]
Number = Annotated[float, Field(allow_inf_nan=False, ge=-100000, le=100000)]
# Media Pool bin (folder) names: no path separators or control characters.
BinName = Annotated[
    str, Field(min_length=1, max_length=128, pattern=r"^[^/\\\x00-\x1f]+$")
]
BinPath = Annotated[list[BinName], Field(max_length=8)]


class CopyTimeline(StrictModel):
    kind: Literal["copy_timeline"]
    name: Name


class CopyProject(StrictModel):
    kind: Literal["copy_project"]
    name: Name
    backup_path: str = Field(min_length=1, max_length=4096)


class RelinkMedia(StrictModel):
    kind: Literal["relink_media"]
    media_id: Identifier
    expected_old_path: str = Field(min_length=1, max_length=4096)
    new_path: str = Field(min_length=1, max_length=4096)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    size: int = Field(ge=1, le=2147483648)
    expected_frames: int = Field(ge=1, le=100000000)
    expected_fps: float = Field(gt=0, le=240, allow_inf_nan=False)
    expected_resolution: str = Field(pattern=r"^\d{1,5}x\d{1,5}$")
    expected_codec: str = Field(min_length=1, max_length=128)


class TrackEdit(StrictModel):
    kind: Literal["track"]
    track_type: Literal["video", "audio"]
    index: int = Field(ge=1, le=128)
    action: Literal["add", "name", "enable", "lock"]
    name: Name = "Connector track"
    enabled: bool = True


class AppendClip(StrictModel):
    kind: Literal["append_clip"]
    media_id: Identifier
    start: Frame
    end: Frame
    media_type: Literal[1, 2] = 1
    record_frame: Frame | None = None
    track_index: int | None = Field(default=None, ge=1, le=128)

    @model_validator(mode="after")
    def order(self):
        if self.end <= self.start:
            raise ValueError("exclusive end must follow start")
        if (self.record_frame is None) != (self.track_index is None):
            raise ValueError("record_frame and track_index must be specified together")
        return self


class Transform(StrictModel):
    kind: Literal["transform"]
    clip_id: Identifier
    pan: Number = 0.0
    tilt: Number = 0.0
    zoom_x: float = Field(default=1.0, ge=0.01, le=100, allow_inf_nan=False)
    zoom_y: float = Field(default=1.0, ge=0.01, le=100, allow_inf_nan=False)
    rotation: float = Field(default=0.0, ge=-360, le=360, allow_inf_nan=False)
    opacity: float = Field(default=100.0, ge=0, le=100, allow_inf_nan=False)


class Marker(StrictModel):
    kind: Literal["marker"]
    frame: Frame
    name: Name
    note: str = Field(default="", max_length=1024)
    color: Literal["Blue", "Green", "Red", "Yellow", "Purple", "Cyan"] = "Blue"
    duration: int = Field(default=1, ge=1, le=100000)


class Title(StrictModel):
    kind: Literal["title"]
    timecode: str = Field(pattern=r"^\d{2}:\d{2}:\d{2}[:;]\d{2}$")
    text: str = Field(min_length=1, max_length=4096)


class ImportMedia(StrictModel):
    kind: Literal["import_media"]
    paths: list[str] = Field(min_length=1, max_length=20)


class VoiceIsolation(StrictModel):
    kind: Literal["voice_isolation"]
    track: int = Field(ge=1, le=128)
    enabled: bool
    amount: int = Field(ge=0, le=100)


class FairlightPreset(StrictModel):
    kind: Literal["fairlight_preset"]
    name: Name


class CDL(StrictModel):
    kind: Literal["cdl"]
    clip_id: Identifier
    node: int = Field(ge=1, le=100)
    slope: list[Number] = Field(
        default_factory=lambda: [1.0, 1.0, 1.0], min_length=3, max_length=3
    )
    offset: list[Number] = Field(
        default_factory=lambda: [0.0, 0.0, 0.0], min_length=3, max_length=3
    )
    power: list[Number] = Field(
        default_factory=lambda: [1.0, 1.0, 1.0], min_length=3, max_length=3
    )
    saturation: float = Field(default=1.0, ge=0, le=10, allow_inf_nan=False)


class LUT(StrictModel):
    kind: Literal["lut"]
    clip_id: Identifier
    node: int = Field(ge=1, le=100)
    path: str = Field(min_length=1, max_length=4096)


# Only these built-in operators and inputs; never Loader/Saver/Custom/Fuse/Script.
NODE_INPUTS = {
    "Background": {
        "TopLeftRed",
        "TopLeftGreen",
        "TopLeftBlue",
        "TopLeftAlpha",
        "Width",
        "Height",
    },
    "TextPlus": {
        "StyledText",
        "Font",
        "Style",
        "Size",
        "Red1",
        "Green1",
        "Blue1",
        "Alpha1",
        "Center",
    },
    "Merge": {"Blend", "Center", "Size", "Angle"},
    "Transform": {"Center", "Size", "Angle"},
    "Blur": {"XBlurSize", "YBlurSize"},
    "RectangleMask": {"Center", "Width", "Height", "SoftEdge"},
    "EllipseMask": {"Center", "Width", "Height", "SoftEdge"},
    "MediaOut": set(),
}
PORTS = {
    "Merge": {"Background", "Foreground", "EffectMask"},
    "Transform": {"Input", "EffectMask"},
    "Blur": {"Input", "EffectMask"},
    "MediaOut": {"Input"},
    "Background": {"EffectMask"},
    "TextPlus": {"EffectMask"},
    "RectangleMask": set(),
    "EllipseMask": set(),
}


class Point(StrictModel):
    x: float = Field(ge=-10, le=10, allow_inf_nan=False)
    y: float = Field(ge=-10, le=10, allow_inf_nan=False)


class Key(StrictModel):
    frame: Frame
    value: Number


class Node(StrictModel):
    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,31}$")
    tool: Literal[
        "Background",
        "TextPlus",
        "Merge",
        "Transform",
        "Blur",
        "RectangleMask",
        "EllipseMask",
        "MediaOut",
    ]
    inputs: dict[str, float | str | Point] = Field(default_factory=dict, max_length=12)
    keyframes: dict[str, list[Key]] = Field(default_factory=dict, max_length=6)

    @model_validator(mode="after")
    def safe_inputs(self):
        for key, value in self.inputs.items():
            if key not in NODE_INPUTS[self.tool]:
                raise ValueError("input not allowed")
            if key in ("StyledText", "Font", "Style"):
                if not isinstance(value, str) or len(value) > 4096:
                    raise ValueError("invalid text")
                if key in ("Font", "Style") and any(
                    c in value for c in ("/", "\\", "\n", "\r")
                ):
                    raise ValueError("font names only")
            elif key == "Center":
                if not isinstance(value, Point):
                    raise ValueError("Center must be a point")
            elif not isinstance(value, (int, float)) or not -100000 <= value <= 100000:
                raise ValueError("invalid numeric input")
            if key in ("Width", "Height") and not 0 < float(value) <= 8192:
                raise ValueError("dimension out of bounds")
            if key in ("XBlurSize", "YBlurSize") and not 0 <= float(value) <= 100:
                raise ValueError("blur out of bounds")
        for key, frames in self.keyframes.items():
            if key not in NODE_INPUTS[self.tool] or key in (
                "StyledText",
                "Font",
                "Style",
                "Center",
                "Width",
                "Height",
            ):
                raise ValueError("only scalar animation supported")
            if not 1 <= len(frames) <= 128 or len({k.frame for k in frames}) != len(
                frames
            ):
                raise ValueError("invalid keyframes")
        return self


class Edge(StrictModel):
    source: str = Field(max_length=32)
    target: str = Field(max_length=32)
    input: str = Field(max_length=32)


class FusionBuild(StrictModel):
    kind: Literal["fusion_build"]
    clip_id: Identifier
    nodes: list[Node] = Field(min_length=1, max_length=24)
    edges: list[Edge] = Field(max_length=48)

    @model_validator(mode="after")
    def graph(self):
        nodes = {n.id: n for n in self.nodes}
        if (
            len(nodes) != len(self.nodes)
            or sum(n.tool == "MediaOut" for n in self.nodes) != 1
        ):
            raise ValueError("unique node IDs and exactly one MediaOut required")
        incoming = set()
        adj = {n: [] for n in nodes}
        for edge in self.edges:
            if edge.source not in nodes or edge.target not in nodes:
                raise ValueError("unknown node")
            if (
                edge.input not in PORTS[nodes[edge.target].tool]
                or nodes[edge.source].tool == "MediaOut"
            ):
                raise ValueError("unsafe port")
            pair = (edge.target, edge.input)
            if pair in incoming:
                raise ValueError("multiple sources for one input")
            incoming.add(pair)
            adj[edge.source].append(edge.target)
        visited = set()
        active = set()

        def visit(node):
            if node in active:
                raise ValueError("cyclic graph")
            if node in visited:
                return
            active.add(node)
            for nxt in adj[node]:
                visit(nxt)
            active.remove(node)
            visited.add(node)

        for node in nodes:
            visit(node)
        return self


class QueueRender(StrictModel):
    kind: Literal["queue_render"]
    directory: str = Field(min_length=1, max_length=4096)
    name: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    format: Literal["mov", "mp4", "wav"]
    codec: str = Field(pattern=r"^[A-Za-z0-9_ -]{1,64}$")
    export_video: bool = True
    export_audio: bool = True
    preset: Name | None = None

    @model_validator(mode="after")
    def render_mode(self):
        if not self.export_video and not self.export_audio:
            raise ValueError("at least one output stream required")
        if self.export_video and self.format == "wav":
            raise ValueError("WAV cannot contain video")
        if self.preset is None:
            self.preset = "H.264 Master" if self.export_video else "Audio Only"
        return self


class StartRender(StrictModel):
    kind: Literal["start_render"]
    job_id: Identifier


class BinEdit(StrictModel):
    """Create a Media Pool bin, or move items/timelines/bins into one. Never deletes.

    Bins are addressed by name path below the Media Pool root (empty list = root).
    """

    kind: Literal["bin"]
    action: Literal["create", "move"]
    # create: new bin `name` under `parent_path`.
    name: BinName | None = None
    parent_path: BinPath = Field(default_factory=list)
    # move: destination bin plus what to move into it.
    dest_path: BinPath = Field(default_factory=list)
    media_ids: list[Identifier] = Field(default_factory=list, max_length=50)
    timeline_ids: list[Identifier] = Field(default_factory=list, max_length=20)
    bin_paths: list[BinPath] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def shape(self):
        moves = self.media_ids or self.timeline_ids or self.bin_paths
        if self.action == "create":
            if self.name is None:
                raise ValueError("bin name required for create")
            if moves or self.dest_path:
                raise ValueError("create does not accept move fields")
        else:
            if self.name is not None or self.parent_path:
                raise ValueError("move does not accept create fields")
            if not moves:
                raise ValueError("move needs media_ids, timeline_ids or bin_paths")
            if len(set(self.media_ids)) != len(self.media_ids) or len(
                set(self.timeline_ids)
            ) != len(self.timeline_ids):
                raise ValueError("duplicate ids")
            if any(not path for path in self.bin_paths):
                raise ValueError("the Media Pool root cannot be moved")
            if len({tuple(path) for path in self.bin_paths}) != len(self.bin_paths):
                raise ValueError("duplicate bin paths")
        return self

ClipColorName = Literal[
    "Orange", "Apricot", "Yellow", "Lime", "Olive", "Green", "Teal", "Navy",
    "Blue", "Purple", "Violet", "Pink", "Tan", "Beige", "Brown", "Chocolate",
]
FlagColorName = Literal[
    "Blue", "Cyan", "Green", "Yellow", "Red", "Pink", "Purple", "Fuchsia",
    "Rose", "Lavender", "Sky", "Mint", "Lemon", "Sand", "Cocoa", "Cream",
]
Float = Annotated[float, Field(allow_inf_nan=False)]
EffectId = Annotated[
    str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_. :+/()-]+$")
]
ClipIds = Annotated[
    list[Identifier], Field(min_length=1, max_length=50)
]


def _unique(values):
    if len(set(values)) != len(values):
        raise ValueError("duplicate ids")


class ClipEdit(StrictModel):
    """Enable/disable, clip color, name or a flag on one clip (working copy only)."""

    kind: Literal["clip"]
    clip_id: Identifier
    enabled: bool | None = None
    color: ClipColorName | Literal["none"] | None = None
    name: Name | None = None
    flag: FlagColorName | None = None

    @model_validator(mode="after")
    def something(self):
        if all(v is None for v in (self.enabled, self.color, self.name, self.flag)):
            raise ValueError("clip edit needs enabled, color, name or flag")
        return self


class DeleteClips(StrictModel):
    """Remove clips from the registered working copy only. Never touches media or originals."""

    kind: Literal["delete_clips"]
    clip_ids: ClipIds
    ripple: bool = False

    @model_validator(mode="after")
    def unique(self):
        _unique(self.clip_ids)
        return self


class Trim(StrictModel):
    """Trim in (positive) or extend (negative) the head and/or tail of a clip."""

    kind: Literal["trim"]
    clip_id: Identifier
    head_frames: int = Field(default=0, ge=-1000000, le=1000000)
    tail_frames: int = Field(default=0, ge=-1000000, le=1000000)
    update_linked: bool = True

    @model_validator(mode="after")
    def something(self):
        if self.head_frames == 0 and self.tail_frames == 0:
            raise ValueError("trim needs a non-zero head_frames or tail_frames")
        return self


class Move(StrictModel):
    """Move clips (leftmost one lands on start_frame, others keep their offsets)."""

    kind: Literal["move"]
    clip_ids: ClipIds
    start_frame: Frame | None = None
    track_index: int | None = Field(default=None, ge=1, le=128)
    move_linked: bool = True

    @model_validator(mode="after")
    def something(self):
        _unique(self.clip_ids)
        if self.start_frame is None and self.track_index is None:
            raise ValueError("move needs start_frame and/or track_index")
        return self


class Fades(StrictModel):
    """Fade in/out durations in frames on a clip's video or audio fader."""

    kind: Literal["fades"]
    clip_id: Identifier
    fade_in: int | None = Field(default=None, ge=0, le=100000)
    fade_out: int | None = Field(default=None, ge=0, le=100000)

    @model_validator(mode="after")
    def something(self):
        if self.fade_in is None and self.fade_out is None:
            raise ValueError("fades needs fade_in and/or fade_out")
        return self


class AudioProps(StrictModel):
    """Native Inspector audio properties of an audio clip (Resolve 21.1+)."""

    kind: Literal["audio"]
    clip_id: Identifier
    volume_db: float | None = Field(default=None, ge=-100, le=30, allow_inf_nan=False)
    pan: float | None = Field(default=None, ge=-100, le=100, allow_inf_nan=False)
    pitch_semitones: float | None = Field(default=None, ge=-24, le=24, allow_inf_nan=False)
    pitch_cents: float | None = Field(default=None, ge=-100, le=100, allow_inf_nan=False)
    voice_isolation_enabled: bool | None = None
    voice_isolation_amount: int | None = Field(default=None, ge=0, le=100)
    dialogue_leveler_enabled: bool | None = None
    dialogue_leveler_output_gain_db: float | None = Field(
        default=None, ge=0, le=6, allow_inf_nan=False
    )

    @model_validator(mode="after")
    def something(self):
        if all(
            getattr(self, f) is None for f in type(self).model_fields if f not in ("kind", "clip_id")
        ):
            raise ValueError("audio needs at least one property")
        return self


class Transition(StrictModel):
    """Add a transition at the start or end of a clip (needs handle frames)."""

    kind: Literal["transition"]
    clip_id: Identifier
    type: Annotated[
        str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9 +./()-]+$")
    ]
    category: Literal["simple", "fusion", "ofx", "audio"] = "simple"
    position: Literal["start", "end"]
    alignment: Literal["left", "center", "right"] = "center"
    duration: int | None = Field(default=None, ge=1, le=1000)


class Speed(StrictModel):
    kind: Literal["speed"]
    clip_id: Identifier
    percentage: float = Field(ge=0, le=1000, allow_inf_nan=False)
    pitch_correction: bool | None = None
    stretch_keyframes: bool = False
    ripple: bool = False


class EffectEdit(StrictModel):
    """Apply, remove or enable/disable a Fusion/OFX/audio effect on a clip."""

    kind: Literal["effect"]
    clip_id: Identifier
    action: Literal["add", "remove", "enable"]
    category: Literal["fusion", "ofx", "audio"]
    effect_id: EffectId | None = None
    index: int | None = Field(default=None, ge=1, le=64)
    enabled: bool | None = None

    @model_validator(mode="after")
    def shape(self):
        if self.action == "add":
            if self.effect_id is None or self.index is not None or self.enabled is not None:
                raise ValueError("add needs effect_id only")
        elif self.action == "remove":
            if self.index is None or self.effect_id is not None or self.enabled is not None:
                raise ValueError("remove needs index only")
        else:
            if self.index is None or self.enabled is None or self.effect_id is not None:
                raise ValueError("enable needs index and enabled")
        return self


class RectMask(StrictModel):
    center_x: float = Field(ge=0, le=1, allow_inf_nan=False)
    center_y: float = Field(ge=0, le=1, allow_inf_nan=False)
    width: float = Field(gt=0, le=2, allow_inf_nan=False)
    height: float = Field(gt=0, le=2, allow_inf_nan=False)
    soft_edge: float = Field(default=0.0, ge=0, le=1, allow_inf_nan=False)
    invert: bool = False


class Sharpen(StrictModel):
    """Sharpen a clip with a new Fusion comp (MediaIn -> tool -> MediaOut), optionally masked."""

    kind: Literal["sharpen"]
    clip_id: Identifier
    tool: Literal["Sharpen", "UnsharpMask"] = "Sharpen"
    amount: float = Field(default=0.5, ge=0, le=10, allow_inf_nan=False)
    kernel_size: float = Field(default=10.0, ge=0, le=100, allow_inf_nan=False)
    gain: float = Field(default=1.0, ge=0, le=10, allow_inf_nan=False)
    threshold: float = Field(default=0.0, ge=0, le=1, allow_inf_nan=False)
    mask: RectMask | None = None
    # Comp to re-activate if the build fails. Required when the clip already has several
    # comps (Resolve exposes no "active comp" read, so the previous one cannot be inferred).
    restore_comp: Name | None = None


class FusionComp(StrictModel):
    """List, activate or delete one Fusion composition of a clip (working copies only)."""

    kind: Literal["fusion_comp"]
    clip_id: Identifier
    action: Literal["list", "activate", "delete"]
    name: Name | None = None
    # delete only: comp to activate before the delete (the deleted comp may be the active one).
    activate_after: Name | None = None

    @model_validator(mode="after")
    def shape(self):
        if self.action == "list":
            if self.name is not None or self.activate_after is not None:
                raise ValueError("list takes no name")
        elif self.name is None:
            raise ValueError(self.action + " needs name")
        if self.action != "delete" and self.activate_after is not None:
            raise ValueError("activate_after only applies to delete")
        if self.action == "delete" and self.activate_after == self.name:
            raise ValueError("activate_after must differ from the comp being deleted")
        return self


class ClipProps(StrictModel):
    """Video Inspector properties: crop, flip, composite, retime/scaling/resize filter."""

    kind: Literal["clip_props"]
    clip_id: Identifier
    crop_left: float | None = Field(default=None, ge=0, le=20000, allow_inf_nan=False)
    crop_right: float | None = Field(default=None, ge=0, le=20000, allow_inf_nan=False)
    crop_top: float | None = Field(default=None, ge=0, le=20000, allow_inf_nan=False)
    crop_bottom: float | None = Field(default=None, ge=0, le=20000, allow_inf_nan=False)
    crop_softness: float | None = Field(default=None, ge=-100, le=100, allow_inf_nan=False)
    flip_x: bool | None = None
    flip_y: bool | None = None
    composite_mode: int | None = Field(default=None, ge=0, le=40)
    opacity: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    distortion: float | None = Field(default=None, ge=-1, le=1, allow_inf_nan=False)
    retime_process: int | None = Field(default=None, ge=0, le=3)
    motion_estimation: int | None = Field(default=None, ge=0, le=7)
    scaling: int | None = Field(default=None, ge=0, le=4)
    resize_filter: int | None = Field(default=None, ge=0, le=15)

    @model_validator(mode="after")
    def something(self):
        if all(
            getattr(self, f) is None for f in type(self).model_fields if f not in ("kind", "clip_id")
        ):
            raise ValueError("clip_props needs at least one property")
        return self


class Grade(StrictModel):
    """Copy a clip's grade onto others, or apply an exported DRX still, in a new color version."""

    kind: Literal["grade"]
    action: Literal["copy", "drx"]
    source_clip_id: Identifier | None = None
    clip_ids: ClipIds
    path: str | None = Field(default=None, min_length=1, max_length=4096)
    grade_mode: int = Field(default=0, ge=0, le=2)

    @model_validator(mode="after")
    def shape(self):
        _unique(self.clip_ids)
        if self.action == "copy":
            if self.source_clip_id is None or self.path is not None:
                raise ValueError("copy needs source_clip_id only")
            if self.source_clip_id in self.clip_ids:
                raise ValueError("source clip cannot be a target")
        elif self.path is None or self.source_clip_id is not None:
            raise ValueError("drx needs path only")
        return self


class Normalize(StrictModel):
    """Experimental: Timeline.NormalizeAudioLevel on audio clips (can be slow)."""

    kind: Literal["normalize"]
    clip_ids: Annotated[list[Identifier], Field(min_length=1, max_length=20)]
    mode: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9 +./()-]+$")]
    target_level: float | None = Field(default=None, ge=-100, le=0, allow_inf_nan=False)
    target_loudness: float | None = Field(default=None, ge=-100, le=0, allow_inf_nan=False)
    level_mode: Literal["relative", "independent"] = "relative"

    @model_validator(mode="after")
    def unique(self):
        _unique(self.clip_ids)
        return self


Action = Annotated[
    CopyTimeline
    | CopyProject
    | RelinkMedia
    | TrackEdit
    | AppendClip
    | Transform
    | Marker
    | Title
    | ImportMedia
    | VoiceIsolation
    | FairlightPreset
    | CDL
    | LUT
    | FusionBuild
    | QueueRender
    | StartRender
    | BinEdit
    | ClipEdit
    | DeleteClips
    | Trim
    | Move
    | Fades
    | AudioProps
    | Transition
    | Speed
    | EffectEdit
    | Sharpen
    | FusionComp
    | ClipProps
    | Grade
    | Normalize,
    Field(discriminator="kind"),
]
ACTION = TypeAdapter(Action)


class Plan(StrictModel):
    command_id: str = Field(
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
    )
    project_id: Identifier
    timeline_id: Identifier
    action: Action


def make_plan(project_id, timeline_id, action):
    return Plan(
        command_id=str(uuid.uuid4()),
        project_id=project_id,
        timeline_id=timeline_id,
        action=action,
    )


class Preparation(StrictModel):
    project_id: Identifier
    timeline_id: Identifier
    action: Action


def prepare(payload):
    request = Preparation.model_validate(payload)
    plan = make_plan(request.project_id, request.timeline_id, request.action)
    return {
        "plan": plan.model_dump(mode="json"),
        "digest": digest(plan),
        "requires_local_approval": False,
    }


def digest(plan):
    # RFC8785 makes the same numeric/Unicode JSON hash on Python and Node.js.
    return hashlib.sha256(rfc8785.dumps(plan.model_dump(mode="json"))).hexdigest()
