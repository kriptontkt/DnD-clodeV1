"""Names-only audit, except campaign.json's folder field. Never read manifests."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dndapp import game


def old_access(root, rel):
    full = os.path.realpath(os.path.join(root, rel))
    canonical = os.path.relpath(full, root).replace(os.sep, "/")
    ctype = game.WEB_TYPES.get(os.path.splitext(full)[1].lower())
    if rel in ("journal.json", "chronicle.json", "party.json"):
        ctype = "application/json"
    return bool(ctype and full.startswith(root + os.sep)
                and not game.HIDDEN_RE.search(canonical)
                and not (canonical.lower().endswith(game.TEXT_EXT) and game.SAVE_RE.search(canonical))
                and canonical.lower() != "campaign.md"
                and not any(p.startswith(".") for p in canonical.split("/"))
                and os.path.isfile(full))


def audit(parent, summary=False):
    _, dirs, _ = next(os.walk(parent), (None, [], []))
    external_count, settings_errors = 0, 0
    manifests = []
    if not summary:
        print("campaign\text\tbefore\tafter")
    for number, name in enumerate(sorted(dirs), 1):
        root = os.path.realpath(os.path.join(parent, name))
        folder = ""
        try:
            with open(os.path.join(root, "campaign.json"), encoding="utf-8") as f:
                folder = json.load(f).get("folder") or ""
            if not isinstance(folder, str):
                settings_errors += 1
                folder = ""
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError):
            settings_errors += 1
        if folder:
            world = os.path.realpath(os.path.expanduser(folder))
            external_count += os.path.normcase(world) != os.path.normcase(root)
            root = world
        has_manifest = os.path.lexists(os.path.join(root, "public.json"))
        manifests.append((number, int(has_manifest)))
        if summary:
            continue
        before, after = Counter(), Counter()
        for dp, dns, files in os.walk(root, followlinks=False):
            dns[:] = [d for d in dns if not os.path.islink(os.path.join(dp, d))]
            for fn in files:
                rel = os.path.relpath(os.path.join(dp, fn), root).replace(os.sep, "/")
                has_manifest |= rel.lower() == "public.json"
                ext = os.path.splitext(fn)[1].lower() or "(none)"
                if old_access(root, rel):
                    before[ext] += 1
                if game.world_access(rel, root=root, patterns=None, warn=False):
                    after[ext] += 1
        extensions = sorted(set(before) | set(after))
        if not extensions:
            print(f"{number}\t-\t0\t{'unknown' if has_manifest else 0}")
        for ext in extensions:
            print(f"{number}\t{ext}\t{before[ext]}\t{'unknown' if has_manifest else after[ext]}")
    # Numeric summary: campaigns / external worlds / unreadable settings;
    # subsequent rows: campaign number / manifest exists (1=yes, 0=no).
    print(len(dirs), external_count, settings_errors)
    for number, present in manifests:
        print(number, present)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaigns", type=Path)
    parser.add_argument("--summary", action="store_true", help="numeric summary only")
    args = parser.parse_args()
    audit(args.campaigns, args.summary)
