# SPDX-License-Identifier: Apache-2.0
"""The palette: the colours a generated diagram is drawn in, by role.

The skill's styles are written in house colours, one per role (HOUSE below). A palette
gives each role the colour to draw it in. The skill ships a neutral palette in
assets/palette.toml; a binding replaces any role in its [palette] table, directly or
through `file`, a palette file of its own beside the binding, so an organisation keeps
its brand colours in its own repository and the skill carries none.

Every file the skill writes (draw.io, the views, the walkthrough) is passed through
`apply`, which maps each house colour to its role's palette colour. A diagram read back
for sync or restyle is passed through `to_house` first, so the skill recognises the
styles it generated whatever palette drew them.
"""
from __future__ import annotations

import os
import re

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    tomllib = None

# role: the house colour the skill's styles are written in.
HOUSE = {
    "accent": "#002F6B",          # connections, port squares, a composite's boundary
    "primary_fill": "#E0EFF2",    # a runtime or local box, a composite's part
    "primary_stroke": "#0B909F",
    "secondary_fill": "#FFF4E5",  # a chosen product (physical) or a role awaiting one (logical)
    "secondary_stroke": "#ED6B06",
    "flow": "#0F766E",            # a composite's internal connections
    "region": "#B4A5E0",          # a participating pattern's outline
    "risk": "#C25B54",            # risk badges and scenario flows
    "alert": "#DC2626",           # a badge that needs attention
    "highlight": "#D6453D",       # the walkthrough's arrows and step badges
}
ROLES = tuple(HOUSE)
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
DEFAULT_FILE = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..",
                                             "assets", "palette.toml"))


def _read(path: str) -> dict:
    if tomllib is None:
        raise SystemExit("  ! reading a palette file needs Python 3.11 or newer (tomllib)")
    try:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    except FileNotFoundError:
        raise SystemExit(f"  ! palette file {path} not found")
    except tomllib.TOMLDecodeError as ex:
        raise SystemExit(f"  ! {path} is not valid TOML: {ex}")
    return raw.get("palette", raw)


def _check(where: str, table: dict) -> dict:
    out = {}
    for role, colour in (table or {}).items():
        if role == "file":
            continue
        if role not in HOUSE:
            raise SystemExit(f"  ! {where}: [palette] {role} is not a role; the roles are "
                             f"{', '.join(ROLES)}")
        if not HEX.match(str(colour)):
            raise SystemExit(f"  ! {where}: [palette] {role} = {colour!r}; expected #RRGGBB")
        out[role] = str(colour).upper()
    return out


def default() -> dict:
    """The skill's own palette: every role, from assets/palette.toml."""
    pal = dict(HOUSE)
    if os.path.exists(DEFAULT_FILE):
        pal.update(_check(DEFAULT_FILE, _read(DEFAULT_FILE)))
    return pal


def resolve(table: dict | None, root: str = "", where: str = "binding") -> dict:
    """The palette a binding draws in: the skill's default, then the binding's `file`,
    then the roles its [palette] table sets."""
    pal = default()
    table = table or {}
    if table.get("file"):
        path = os.path.join(root or ".", str(table["file"]))
        pal.update(_check(path, _read(path)))
    pal.update(_check(where, table))
    for role, other, colour in collisions(pal):
        raise SystemExit(f"  ! {where}: [palette] {role} = {colour} is also {other}; a diagram "
                         f"read back could not tell them apart. Give {role} a colour of its own.")
    return pal


ROLE_TOKEN = re.compile(r"\{([a-z_]+)\}")


def style_roles(style: dict, where: str = "binding") -> dict:
    """[style] with each `{role}` placeholder written as that role's house colour, so the
    palette draws it: `fillColor={primary_fill}` follows the palette, a hex stays fixed."""
    def one(value):
        if not isinstance(value, str):
            return value

        def role(m):
            if m.group(1) not in HOUSE:
                raise SystemExit(f"  ! {where}: [style] names {{{m.group(1)}}}, which is not a "
                                 f"palette role; the roles are {', '.join(ROLES)}")
            return HOUSE[m.group(1)]
        return ROLE_TOKEN.sub(role, value)
    return {k: one(v) for k, v in (style or {}).items()}


def _mapping(pal: dict, reverse: bool = False) -> dict:
    pairs = {HOUSE[r].upper(): (pal or {}).get(r, HOUSE[r]).upper() for r in ROLES}
    pairs = {h: p for h, p in pairs.items() if h != p}
    if reverse:
        back = {}
        for h, p in pairs.items():
            back.setdefault(p, h)
        return back
    return pairs


def _swap(text: str, mapping: dict) -> str:
    if not mapping or not text:
        return text
    pattern = re.compile("|".join(re.escape(k) for k in mapping), re.IGNORECASE)
    return pattern.sub(lambda m: mapping[m.group(0).upper()], text)


def apply(text: str, pal: dict | None) -> str:
    """`text` with each house colour replaced by its role's colour in `pal`."""
    return _swap(text, _mapping(pal))


def to_house(text: str, pal: dict | None) -> str:
    """The inverse of `apply`, so styles drawn in `pal` compare equal to the house styles."""
    return _swap(text, _mapping(pal, reverse=True))


# Colours the skill's styles use that no role owns: text, panels, the page, greys. A role
# drawn in one of these could not be told apart from it when a diagram is read back.
FIXED = ("#FFFFFF", "#000000", "#1F2A3D", "#1F2A37", "#202A36", "#334155", "#3A4654",
         "#5A5A5A", "#64748B", "#94A3B8", "#DEDEDE", "#F1F5F9", "#F8FAFC")


def collisions(pal: dict) -> list:
    """(role, other, colour) for each role drawn in the colour of another role or of a
    colour no role owns, which a diagram read back could not then tell apart."""
    seen = {c: f"fixed {c}" for c in FIXED}
    out = []
    for r in ROLES:
        c = pal.get(r, HOUSE[r]).upper()
        if c != HOUSE[r].upper() and c in seen:
            out.append((r, seen[c], c))
        seen.setdefault(c, r)
    return out


def tree_apply(root, pal, inverse: bool = False) -> None:
    """Map the colours in every style and background of a parsed draw.io tree in place."""
    fn = to_house if inverse else apply
    if not _mapping(pal, reverse=inverse):
        return
    for el in root.iter():
        for attr in ("style", "background"):
            v = el.get(attr)
            if v:
                el.set(attr, fn(v, pal))
