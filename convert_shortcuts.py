#!/usr/bin/env python3
"""convert_shortcuts.py

Bridge Adobe Premiere Pro keyboard shortcuts (.kys XML) to a Kdenlive
.shortcuts (INI) file.

Inputs:
    --shortcuts   path to a Kdenlive .shortcuts file that provides the
                  existing (partial) Premiere -> Kdenlive action dictionary.
                  The file is used as the base: all of its entries are
                  preserved and the ones we can translate are overridden
                  with the bindings from the .kys file.
    --kys         path to a Premiere Pro exported .kys XML file.

Outputs:
    --out-shortcuts   mapped.shortcuts -- valid Kdenlive shortcuts INI file.
    --out-unmapped    unmapped.txt    -- list of Premiere commands that had
                                         key assignments but could not be
                                         translated (with a reason).

Use --dry-run to print the mapping table instead of writing files.
"""

import argparse
import configparser
import sys
import xml.etree.ElementTree as ET
from collections import OrderedDict


# ---------------------------------------------------------------------------
# Premiere virtualkey integer -> Qt key name
# ---------------------------------------------------------------------------
# The .kys file uses Mac-style virtualkey integers. Below is the mapping the
# task specifies. Where the task listed multiple possibilities for the same
# code we pick the one that matches Kdenlive/Qt naming conventions used in
# the existing .shortcuts file (e.g. "Return", "Del", "Backspace").
VIRTUALKEY_MAP = {
    1: "Space",
    2: "Backspace",
    3: "Tab",
    4: "Backtab",
    7: "F1",
    11: "F5",
    12: "F6",
    35: "Del",
    36: "Return",      # context-dependent (Return/Home); see note above
    37: "End",
    38: "PageUp",
    39: "PageDown",
    42: "Left",
    43: "Right",
    44: "Up",
    45: "Down",
    2147483692: "F1",
    2147483693: "-",
    2147483694: "Right",
    2147483695: "F5",
    2147483696: "F9",
    2147483697: "F1",
    2147483698: "F2",
    2147483699: "F3",
    2147483700: "F4",
    2147483701: "F5",
    2147483702: "F6",
    2147483703: "F7",
    2147483704: "F8",
    2147483705: "F9",
    2147483707: ";",
    2147483709: "=",
    2147483713: "A",
    2147483714: "B",
    2147483715: "C",
    2147483716: "Del",
    2147483717: "E",
    2147483718: "F",
    2147483719: "G",
    2147483720: "H",
    2147483721: "I",
    2147483722: "J",
    2147483723: "K",
    2147483724: "L",
    2147483725: "M",
    2147483726: "N",
    2147483727: "O",
    2147483728: "P",
    2147483729: "Q",
    2147483730: "R",
    2147483731: "S",
    2147483732: "T",
    2147483733: "U",
    2147483734: "V",
    2147483735: "W",
    2147483736: "X",
    2147483737: "Y",
    2147483738: "Z",
    2147483739: "Down",
    2147483740: "\\",
    2147483741: "Up",
    2147483744: "`",
}


# ---------------------------------------------------------------------------
# Manual Premiere command -> Kdenlive action mapping
# ---------------------------------------------------------------------------
# The .shortcuts file is treated as the source of truth for Kdenlive action
# names. The dictionary below pins the critical Premiere -> Kdenlive
# equivalents; these always win over heuristic matches.
PREMIERE_TO_KDENLIVE = {
    "cmd.edit.undo": "edit_undo",
    "cmd.edit.redo": "edit_redo",
    "cmd.edit.copy": "edit_copy",
    "cmd.edit.paste": "edit_paste",
    # cmd.edit.cut has no direct Kdenlive equivalent -- intentionally skipped.
    "cmd.edit.selectall": "select_all_tracks",
    "cmd.edit.rippledelete": "remove_extract",
    "cmd.file.save": "file_save",
    "cmd.file.saveas": "file_save_as",
    "cmd.file.import": "add_clip",
    "cmd.file.new.sequence": "file_new",
    "cmd.sequence.razorateditline": "cut_timeline_clip",
    "cmd.sequence.razorateditline.all": "cut_timeline_all_clips",
    "cmd.transport.toggleplay": "monitor_play",
    "cmd.transport.step.forward": "monitor_seek_forward-one-frame",
    "cmd.transport.step.back": "monitor_seek_backward-one-frame",
    "cmd.transport.shuttle.right": "monitor_seek_forward",
    "cmd.transport.shuttle.left": "monitor_seek_backward",
    "cmd.common.setin": "mark_in",
    "cmd.common.setout": "mark_out",
    "cmd.sequence.lift": "remove_lift",
    "cmd.sequence.extract": "remove_extract",
    "cmd.sequence.matchframe": "locate_clip",
    "cmd.zoom.in": "view_zoom_in",
    "cmd.zoom.out": "view_zoom_out",
    "cmd.clip.group": "group_clip",
    "cmd.clip.ungroup": "ungroup_clip",
    "cmd.clip.speed": "edit_item_speed",
    "cmd.clip.insert": "insert_project_tree",
    "cmd.clip.overlay": "overwrite_to_in_point",
    "cmd.tools.01pointer": "select_tool",
    "cmd.tools.06razor": "razor_tool",
    "cmd.tools.spacer": "spacer_tool",
    "cmd.sequence.applydefaultvideotransition": "auto_transition",
    "cmd.marker.setsequenceinoutmarkeraroundtargetclip": "add_clip_marker",
    "cmd.tlnav.zoomto.sequence": "zoom_fit",
    "cmd.goto.in": "seek_zone_start",
    "cmd.goto.out": "seek_zone_end",
}


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def load_existing_shortcuts(path):
    """Return OrderedDict of kdenlive_action -> keybinding from a
    Kdenlive-format .shortcuts file.

    The value 'none' is kept verbatim, so the existing dictionary can double
    as the base for the output file.
    """
    parser = configparser.RawConfigParser()
    parser.optionxform = str  # preserve case-sensitive keys
    with open(path, "r", encoding="utf-8") as fh:
        parser.read_file(fh)
    result = OrderedDict()
    if "Shortcuts" in parser:
        for key, value in parser.items("Shortcuts"):
            result[key] = value
    return result


def _to_bool(text):
    return (text or "").strip().lower() == "true"


def parse_kys(path):
    """Yield dicts for every <item.N> with a commandname AND a virtualkey.

    Items without a virtualkey are skipped (they have no key assignment).
    """
    tree = ET.parse(path)
    root = tree.getroot()
    for shortcuts in root.iter("shortcuts"):
        for context in list(shortcuts):
            if not context.tag.startswith("context."):
                continue
            context_name = context.tag[len("context."):]
            for item in list(context):
                if not item.tag.startswith("item."):
                    continue
                cmd_el = item.find("commandname")
                vk_el = item.find("virtualkey")
                if cmd_el is None or cmd_el.text is None:
                    continue
                if vk_el is None or vk_el.text is None or not vk_el.text.strip():
                    # No key assignment -- skip silently (task requirement).
                    continue
                yield {
                    "context": context_name,
                    "command": cmd_el.text.strip(),
                    "virtualkey": vk_el.text.strip(),
                    "modifiers": {
                        "command": _to_bool(item.findtext("modifier.command")),
                        "opt":     _to_bool(item.findtext("modifier.opt")),
                        "shift":   _to_bool(item.findtext("modifier.shift")),
                        "ctrl":    _to_bool(item.findtext("modifier.ctrl")),
                    },
                }


# ---------------------------------------------------------------------------
# Translation helpers
# ---------------------------------------------------------------------------

def translate_key(virtualkey):
    """Translate a Premiere virtualkey string/int to a Qt key name or None."""
    try:
        vk = int(virtualkey)
    except (TypeError, ValueError):
        return None
    return VIRTUALKEY_MAP.get(vk)


def build_keybinding(virtualkey, modifiers):
    """Produce a Kdenlive/Qt keybinding string (e.g. 'Ctrl+Shift+K').

    Returns None if the virtualkey cannot be translated.
    """
    key = translate_key(virtualkey)
    if key is None:
        return None
    parts = []
    # On Mac both modifier.command (Cmd) and modifier.ctrl (Ctrl) are treated
    # as Qt Ctrl. If both are set, we still only emit Ctrl once.
    if modifiers.get("command") or modifiers.get("ctrl"):
        parts.append("Ctrl")
    if modifiers.get("opt"):
        parts.append("Alt")
    if modifiers.get("shift"):
        parts.append("Shift")
    parts.append(key)
    return "+".join(parts)


# ---------------------------------------------------------------------------
# Core conversion
# ---------------------------------------------------------------------------

def convert(kys_path, shortcuts_path, out_shortcuts, out_unmapped,
            dry_run=False, stream=sys.stdout):
    existing = load_existing_shortcuts(shortcuts_path)
    # Base the output on the full existing file so the result is a drop-in
    # Kdenlive .shortcuts replacement. Mapped entries overwrite in place.
    output = OrderedDict(existing)

    total = 0
    mapped_count = 0
    unmapped_lines = []
    # kdenlive_action -> (premiere_cmd, keybinding) for collision detection
    write_origin = {}
    # ordered list of successful mappings (for dry-run display)
    mapping_log = []

    for entry in parse_kys(kys_path):
        total += 1
        cmd = entry["command"]
        keybinding = build_keybinding(entry["virtualkey"], entry["modifiers"])

        if keybinding is None:
            unmapped_lines.append(
                f"{cmd} | virtualkey={entry['virtualkey']} | no_key_mapping"
            )
            continue

        kdenlive_action = PREMIERE_TO_KDENLIVE.get(cmd)
        if kdenlive_action is None:
            unmapped_lines.append(f"{cmd} | {keybinding} | no_mapping")
            continue

        if kdenlive_action in write_origin:
            # Two Premiere commands claim the same Kdenlive action. Per
            # spec, keep the last one and log the collision (the previously
            # written command is the loser).
            prev_cmd, prev_key = write_origin[kdenlive_action]
            unmapped_lines.append(
                f"{prev_cmd} | {prev_key} | collision: "
                f"{kdenlive_action} reassigned to {cmd}"
            )

        output[kdenlive_action] = keybinding
        write_origin[kdenlive_action] = (cmd, keybinding)
        mapping_log.append((cmd, kdenlive_action, keybinding))
        mapped_count += 1

    # Summary
    print(f"Total bindings in .kys with a virtualkey: {total}", file=stream)
    print(f"Successfully mapped:                      {mapped_count}",
          file=stream)
    print(f"Unmapped:                                 {len(unmapped_lines)}",
          file=stream)

    if dry_run:
        print("", file=stream)
        print("--- mapping table (dry-run, no files written) ---", file=stream)
        for cmd, kd_action, key in mapping_log:
            print(f"  {cmd:55s} -> {kd_action:35s} = {key}", file=stream)
        print("", file=stream)
        print("--- unmapped ---", file=stream)
        for line in unmapped_lines:
            print(f"  {line}", file=stream)
        return

    _write_shortcuts(out_shortcuts, output)
    _write_unmapped(out_unmapped, unmapped_lines)
    print(f"Wrote {out_shortcuts} and {out_unmapped}", file=stream)


def _write_shortcuts(path, mapping):
    """Write a Kdenlive .shortcuts INI file (no space around '=')."""
    out_parser = configparser.RawConfigParser()
    out_parser.optionxform = str
    out_parser["Shortcuts"] = mapping
    with open(path, "w", encoding="utf-8") as fh:
        out_parser.write(fh, space_around_delimiters=False)


def _write_unmapped(path, lines):
    with open(path, "w", encoding="utf-8") as fh:
        for line in lines:
            fh.write(line + "\n")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kys", default="Premiere pro shortcuts.kys",
                    help="path to Premiere .kys XML (default: %(default)s)")
    ap.add_argument("--shortcuts", default="Premiere Pro 2020.shortcuts",
                    help="path to existing Kdenlive .shortcuts file "
                         "(default: %(default)s)")
    ap.add_argument("--out-shortcuts", default="mapped.shortcuts",
                    help="output .shortcuts path (default: %(default)s)")
    ap.add_argument("--out-unmapped", default="unmapped.txt",
                    help="output unmapped list path (default: %(default)s)")
    ap.add_argument("--dry-run", action="store_true",
                    help="print mapping table instead of writing files")
    args = ap.parse_args(argv)

    convert(
        kys_path=args.kys,
        shortcuts_path=args.shortcuts,
        out_shortcuts=args.out_shortcuts,
        out_unmapped=args.out_unmapped,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
