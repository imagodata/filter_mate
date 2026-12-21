#!/usr/bin/env python3
"""The texts of the agent FilterMate Cloud composes requests with, for the server (core/agent/served.py).

Writes the file the service reads, ``filtermate_cloud/agent_texts.json`` of its repository: the instructions of the
chat and of the look at the map, the descriptions of the tools and of their arguments, and the instructions of the
skills of FilterMate, each under the key a request names it by. Run it from a copy that holds the texts (this
repository, never the published plugin), then propose the file to the repository of the service:

    python3 scripts/export_agent_texts.py --out ../filtermate-cloud/filtermate_cloud/agent_texts.json \
        --merge ../filtermate-cloud/filtermate_cloud/agent_texts.json

``--merge`` keeps every text the file held that this copy no longer has: a plugin already published still names
them, each by a digest of its own words. A file to merge that cannot be read stops the script: written without it, the
file would drop the texts of the plugins published. Without QGIS, like scripts/agent_request_weight.py.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "core"))  # core/__init__.py imports QGIS; core/agent itself does not
sys.path.insert(1, str(ROOT))

from agent import served  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, help="the file to write")
    parser.add_argument("--merge", help="the file the service holds now, whose descriptions are kept")
    options = parser.parse_args(argv)
    texts = served.local_texts()
    if not texts or served.STUBBED:
        print("This copy holds no texts (the published plugin): run it from the repository.", file=sys.stderr)
        return 2
    earlier = {}
    if options.merge:
        try:
            earlier = json.loads(Path(options.merge).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"The file to merge cannot be read: {exc}", file=sys.stderr)
            return 2
        if not isinstance(earlier, dict) or earlier.get("format") != served.FORMAT:
            print("The file to merge is not a file of agent texts.", file=sys.stderr)
            return 2
    bundle = served.bundle(texts, served.openers(), earlier)
    Path(options.out).write_text(json.dumps(bundle, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                                 encoding="utf-8")
    kept = len(bundle["texts"]) - len(texts)
    print(f"{len(bundle['texts'])} texts ({kept} kept from the earlier file), "
          f"{sum(map(len, bundle['texts'].values()))} characters, version {bundle['version']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
