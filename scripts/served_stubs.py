#!/usr/bin/env python3
"""Name the texts of the agent in a copy of the plugin that is zipped: the published plugin holds references, not them.

Decided by Simon on 21/12/2026 (core/agent/served.py): the instructions of the agent, the descriptions of its tools and
of their arguments, and the instructions of its skills are composed by FilterMate Cloud, not shipped in the zip. Run
from the repository, on the copy ``scripts/prepare_plugin_zip.sh --cloud`` is about to zip:

    python3 scripts/served_stubs.py dist/build_tmp/filter_mate [--served ../filtermate-cloud/filtermate_cloud/agent_texts.json]

In the copy:

- what stays in the repository, out of the plugin of FilterMate Cloud, is removed (``OUT_OF_CLOUD``), and so are the
  private parts of the pages (``PRIVATE_PART``);
- the instructions of the chat, of Haiku and of the look at the map, the notes of the chat (core/agent/notes.py), the descriptions of the tools and of their
  arguments (core/agent/**.py, core/agent/tool_catalog.json) and the instructions of the skills of
  FilterMate (skills/<name>/SKILL.md, after the header) become ``{{fm:<key>}}``, the keys of
  scripts/export_agent_texts.py;
- core/agent/served_sizes.json says how long each text is (``served.length``: a request weighs what the model reads).

Then the copy is checked, and nothing is zipped if one check fails:

- a request it sends to FilterMate Cloud (chat, Haiku, look at the map; every tool, every skill loaded) is, byte for
  byte, the one this repository sends;
- nothing of ``OUT_OF_CLOUD`` is left, and the copy goes with an account (``served.CLOUD_ONLY``);
- none of the texts is left in its words: a description the code still writes out, or a piece of a text anywhere in
  the copy (a file that repeats it);
- ``--served``: the file of the texts the service holds names every reference (otherwise the service answers 422
  ``agent_text_unknown``). Export it first: scripts/export_agent_texts.py --merge, then deploy.

Without QGIS, like scripts/export_agent_texts.py.
"""
from __future__ import annotations

import argparse
import ast
import importlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
AGENT = Path("core") / "agent"
SIZES = AGENT / "served_sizes.json"
CATALOG = AGENT / "tool_catalog.json"
SKILLS = Path("skills")
# A text this long is named wherever the code writes it out; a shorter one only where it is a description: the words
# of an argument ("Layer name") may say something else elsewhere.
ANYWHERE = 40
# The sentences of this length of a text are looked for in the copy once its texts are named: no file may hold half.
PIECE = 48
# The files of the copy read for those pieces (pictures, translations and fonts hold no text of the agent).
READ = (".py", ".json", ".md", ".txt", ".ui", ".qml", ".html", ".js", ".yaml", ".yml", ".toml", ".cfg", ".csv")
# Kept in the repository, out of the plugin of FilterMate Cloud (paths of the copy, ``Path.glob`` patterns).
OUT_OF_CLOUD = (
    # For who works on this repository.
    "filtermate_api/README.md",
    # The eval cases of the skills (scripts/agent_eval.py).
    "skills/*/evals.json",
)


# In a page (.md), what stands between ``<!--private-->`` and ``<!--/private-->`` is said of this repository only: it is
# cut from the plugin of FilterMate Cloud and from the public repository (scripts/public_copy.py).
PRIVATE_PART = re.compile(r"<!--\s*private\s*-->.*?<!--\s*/private\s*-->", re.DOTALL)
PRIVATE_MARK = re.compile(r"<!--\s*/?private\s*-->")


def public_text(text: str) -> str:
    """``text`` without its private parts."""
    out = PRIVATE_PART.sub("", text)
    if PRIVATE_MARK.search(out):
        raise ValueError("a private part is opened or closed alone")
    return re.sub(r"\n{3,}", "\n\n", out).rstrip("\n") + "\n" if out != text else text


def _import_agent(root: Path):
    """The package core/agent of ``root`` (``agent``), without QGIS: core/__init__.py imports it, core/agent does not."""
    sys.path[:0] = [str(root / "core"), str(root)]
    return importlib.import_module("agent")


# --- what is named, and how -----------------------------------------------------------------------------------------

def _swaps(served, look_turn) -> Dict[str, str]:
    """Each text the code writes out, and what the copy writes in its place: its reference; for the instructions of the
    look at the map, the references of its three pieces around its two blanks (look_turn.look_prompt fills them)."""
    swaps = {text: served.token(key) for key, text in served.local_texts().items()
             if not key.startswith(served.SKILL_PREFIX)}
    pieces = served.look_pieces(look_turn.LOOK_PROMPT)
    if pieces:
        named = [served.token(served.system_key(kind, piece)) if piece else ""
                 for kind, piece in zip(served.LOOK_KINDS, pieces)]
        swaps[look_turn.LOOK_PROMPT] = (named[0] + served.LOOK_BLANKS[0] + named[1] + served.LOOK_BLANKS[1]
                                        + named[2])
    return swaps


def _descriptions(tree: ast.AST) -> List[ast.expr]:
    """What the code gives as a description: ``description=`` of a call, the value of a ``"description"`` key."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            found += [keyword.value for keyword in node.keywords if keyword.arg == "description"]
        elif isinstance(node, ast.Dict):
            found += [value for key, value in zip(node.keys, node.values)
                      if isinstance(key, ast.Constant) and key.value == "description"]
    return found


def _strings(tree: ast.AST) -> Iterable[ast.Constant]:
    """The texts the code writes out, but the pieces of an f-string (a whole f-string is a description, or nothing)."""
    stack = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.JoinedStr):
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node
        stack.extend(ast.iter_child_nodes(node))


def _inside(node: ast.AST) -> Set[int]:
    return {id(child) for child in ast.walk(node)}


def stub_source(source: bytes, swaps: Dict[str, str], module=None) -> Tuple[bytes, List[Tuple[int, str, str]]]:
    """``source`` (a Python file) with the texts of ``swaps`` named, and what was named: (line, where, reference).

    A description the code composes (an f-string, a sum, a name) is worked out in ``module`` (the same module of the
    repository) when its value is one of the texts; ``module`` None: only the texts written out are named."""
    tree = ast.parse(source)
    starts, offset = [], 0
    for line in source.splitlines(keepends=True):
        starts.append(offset)
        offset += len(line)
    starts.append(offset)

    def span(node):  # the columns of ast are bytes of the line in UTF-8
        return starts[node.lineno - 1] + node.col_offset, starts[node.end_lineno - 1] + node.end_col_offset

    changes: List[Tuple[int, int, str, int, str]] = []
    done: Set[int] = set()
    for node in _descriptions(tree):
        if id(node) in done:
            continue
        if isinstance(node, ast.Constant):
            value = node.value
        elif module is None:
            continue
        else:
            try:
                value = eval(compile(ast.Expression(node), "<description>", "eval"), vars(module))  # nosec B307
            except Exception:  # noqa: BLE001 - names of a function, a call that needs its arguments: not ours to know
                continue
        if isinstance(value, str) and value in swaps:
            changes.append((*span(node), swaps[value], node.lineno, "description"))
            done |= _inside(node)
    for node in _strings(tree):
        if id(node) not in done and node.value in swaps and len(node.value) >= ANYWHERE:
            changes.append((*span(node), swaps[node.value], node.lineno, "text"))
            done.add(id(node))
    out = source
    for start, end, reference, _line, _where in sorted(changes, reverse=True):
        out = out[:start] + repr(reference).encode("utf-8") + out[end:]
    ast.parse(out)  # still Python
    return out, sorted((line, where, reference) for _start, _end, reference, line, where in changes)


def stub_catalog(text: str, swaps: Dict[str, str], served) -> str:
    """tool_catalog.json with its descriptions named."""
    catalog = json.loads(text)
    named = served._described(catalog["tools"], lambda value: swaps.get(value, value))
    for entry in named:
        entry["description"] = swaps.get(entry["description"], entry["description"])
    catalog["tools"] = named
    return json.dumps(catalog, ensure_ascii=False, indent=1) + "\n"


def stub_skill(text: str, served, skills) -> Optional[str]:
    """A SKILL.md with its instructions named after its header; None when it is not a skill of FilterMate."""
    skill = skills.parse(text)
    body = served._skill_texts().get(skill.name)
    if body is None or served.skill_text(skill.body) != body:
        return None
    lines = text.lstrip("\ufeff").replace("\r\n", "\n").split("\n")
    end = next(number for number, line in enumerate(lines[1:], 1) if line.rstrip() == "---")
    stubbed = "\n".join(lines[:end + 1]) + "\n\n" + served.token(served.skill_key(skill.name, body)) + "\n"
    if served.skill_text(skills.parse(stubbed).body) != served.token(served.skill_key(skill.name, body)):
        raise SystemExit(f"skills/{skill.name}/SKILL.md: its header does not read the same once named")
    return stubbed


def out_of_cloud(build: Path) -> List[Path]:
    """What ``build`` holds of ``OUT_OF_CLOUD``."""
    return sorted({path for pattern in OUT_OF_CLOUD for path in build.glob(pattern)})


def leave_out(build: Path) -> List[str]:
    """Remove ``OUT_OF_CLOUD`` from ``build``; what was removed."""
    removed = []
    for path in out_of_cloud(build):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
        removed.append(str(path.relative_to(build)))
    return removed


def cut_private_parts(build: Path) -> List[str]:
    """Rewrites the pages of ``build`` without their private parts; their paths."""
    cut = []
    for path in sorted(build.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        try:
            public = public_text(text)
        except ValueError as exc:
            raise SystemExit(f"  ERROR: {path.relative_to(build)}: {exc}") from None
        if public != text:
            path.write_text(public, encoding="utf-8")
            cut.append(str(path.relative_to(build)))
    return cut


def stub(build: Path) -> Dict[str, Any]:
    """Name the texts in ``build`` and write served_sizes.json; what was named."""
    package = _import_agent(ROOT)
    served = importlib.import_module("agent.served")
    look_turn = importlib.import_module("agent.look_turn")
    skills = importlib.import_module("agent.skills")
    if served.STUBBED:
        raise SystemExit("This repository holds served_sizes.json: run the script from a copy that holds the texts.")
    swaps = _swaps(served, look_turn)
    report: Dict[str, Any] = {"python": {}, "catalog": 0, "skills": []}
    # The agent writes its texts in core/agent alone; elsewhere a "description" may be words the user reads (a file that
    # repeats a text is found by ``check``, and named by hand).
    for path in sorted((build / AGENT).rglob("*.py")):
        relative = path.relative_to(build)
        module = None
        if relative.parent == AGENT:
            try:
                module = importlib.import_module(f"agent.{relative.stem}")
            except Exception:  # noqa: BLE001 - a module of the agent that needs QGIS: its texts written out only
                module = None
        source = path.read_bytes()
        try:
            out, named = stub_source(source, swaps, module)
        except SyntaxError:
            continue  # not Python 3 of this interpreter: nothing of ours
        if named:
            path.write_bytes(out)
            report["python"][str(relative)] = named
    catalog = build / CATALOG
    if catalog.exists():
        before = catalog.read_text(encoding="utf-8")
        after = stub_catalog(before, swaps, served)
        report["catalog"] = after.count("{{fm:")
        catalog.write_text(after, encoding="utf-8")
    for path in sorted((build / SKILLS).glob("*/SKILL.md")):
        stubbed = stub_skill(path.read_text(encoding="utf-8"), served, skills)
        if stubbed is not None:
            path.write_text(stubbed, encoding="utf-8")
            report["skills"].append(path.parent.name)
    sizes = {key: served.weight(key, text) for key, text in sorted(served.local_texts().items())}
    (build / SIZES).write_text(json.dumps(sizes, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    report["sizes"] = len(sizes)
    del package
    return report


# --- what a copy sends ----------------------------------------------------------------------------------------------

def probe(root: Path) -> Dict[str, Any]:
    """What the copy ``root`` sends to FilterMate Cloud, and what it still holds in words (run in a process of its own:
    the copy and the repository are both the package ``agent``)."""
    _import_agent(root)
    from agent import chat_setup, haiku_optimization, look_turn, notes, served, skills  # noqa: F401
    from agent.messages import ROLE_ASSISTANT, ROLE_USER, Message, TextPart, ToolCallPart, ToolResultPart
    from agent.providers import create_provider
    from agent.providers.base import ProviderConfig
    from agent.tool_catalog import USE_TOOLS_TOOL, chat_tools
    from agent.tool_executor import MAX_SKILL_RESULT_CHARS, bounded_json

    def cloud(haiku: bool):
        return create_provider(ProviderConfig("claude-haiku-5-5", base_url="https://filtermate.cloud",
                                              api_key="personal-access", haiku_optimized=haiku))

    messages = [Message(ROLE_USER, (TextPart("Colore les communes par population"),))]
    for number, name in enumerate(sorted(skills.SKILLS)):
        try:
            answer = skills.load(name)
        except KeyError:
            continue  # not one of the chat
        call = ToolCallPart(f"call_{number}", "load_skill", {"name": name})
        messages += [Message(ROLE_ASSISTANT, (call,)),
                     Message(ROLE_USER, (ToolResultPart(call.call_id, bounded_json(answer, MAX_SKILL_RESULT_CHARS)),))]
    call = ToolCallPart("call_notes", "list_layers", {})
    messages += [Message(ROLE_ASSISTANT, (call,)),
                 Message(ROLE_USER, (ToolResultPart(call.call_id, "{}"), TextPart("\n".join(notes.BESIDE_ANSWERS))))]
    tools = list(chat_tools()) + [USE_TOOLS_TOOL]
    bodies = {}
    for haiku in (False, True):
        system = "\n".join([chat_setup.chat_instructions((), available=tools, haiku_optimized=haiku),
                            *notes.IN_INSTRUCTIONS])
        bodies[f"chat haiku={haiku}"] = cloud(haiku).build_request(system, messages, tools).body.decode("utf-8")
    for language, image in (("fr", False), ("en", True)):
        bodies[f"look {language}"] = cloud(False).build_request(look_turn.look_prompt(language, image), [],
                                                               [look_turn.propose_tool()]).body.decode("utf-8")
    words = [text for text in (tool.description for tool in served.static_tools()) if not served.holds_reference(text)]
    for tool in served.static_tools():
        words += [text for text in served.descriptions(tool.input_schema) if not served.holds_reference(text)]
    return {"stubbed": served.STUBBED, "cloud_only": served.CLOUD_ONLY, "bodies": bodies,
            "texts": served.local_texts() if not served.STUBBED else {},
            "instructions": sorted([*served._system_texts(), *served._note_texts()]), "skills": sorted(served._skill_texts()),
            "descriptions": sorted(set(words)), "sizes": served.sizes(),
            "weights": {key: served.weight(key, text) for key, text in served.local_texts().items()}}


def _probe(root: Path) -> Dict[str, Any]:
    done = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--probe", str(root)],
                          capture_output=True, text=True, encoding="utf-8", check=False)
    if done.returncode:
        raise SystemExit(f"The copy {root} cannot be read without QGIS:\n{done.stderr[-4000:]}")
    return json.loads(done.stdout)


def _pieces(text: str) -> Set[str]:
    """The sentences of ``text`` to look for, from ``PIECE`` characters."""
    sentences = (part.strip() for line in text.split("\n") for part in re.split(r"(?<=[.!?])\s+", line))
    return {sentence for sentence in sentences if len(sentence) >= PIECE}


def _sentences(texts: Dict[str, str]) -> Dict[str, List[Tuple[str, str]]]:
    """The sentences of each text, as they are and as JSON writes them; a text too short to have one is left out."""
    return {key: [(sentence, json.dumps(sentence, ensure_ascii=False)[1:-1]) for sentence in found]
            for key, text in texts.items() if (found := _pieces(text))}


def _repeated(content: str, sentences: Dict[str, List[Tuple[str, str]]]) -> List[str]:
    """The keys of the texts ``content`` repeats: half of their sentences at least. One sentence of a skill in a message
    of a tool, a link the change log gives too, are not the skill."""
    return sorted(key for key, held in sentences.items()
                  if 2 * sum(plain in content or (escaped != plain and escaped in content)
                             for plain, escaped in held) >= len(held))


def _left_in_words(build: Path, texts: Dict[str, str]) -> Dict[str, List[str]]:
    """The files of ``build`` that repeat a text, with the keys of those texts."""
    sentences = _sentences(texts)
    found: Dict[str, List[str]] = {}
    for path in sorted(build.rglob("*")):
        if path.is_file() and path.suffix.lower() in READ:
            keys = _repeated(path.read_text(encoding="utf-8", errors="replace"), sentences)
            if keys:
                found[str(path.relative_to(build))] = keys
    return found


def check(build: Path, served_file: Optional[Path]) -> List[str]:
    """What is wrong with the copy ``build``: nothing when it may be zipped."""
    source, copy = _probe(ROOT), _probe(build)
    problems = []
    if source["stubbed"] or not copy["stubbed"]:
        problems.append("the repository must hold the texts and the copy served_sizes.json")
    if not copy["cloud_only"]:
        problems.append("the copy does not go with an account of FilterMate Cloud")
    left_out = out_of_cloud(build)
    if left_out:
        problems.append("the copy holds what stays in the repository: "
                        + ", ".join(str(path.relative_to(build)) for path in left_out[:5]))
    for name, body in source["bodies"].items():
        if copy["bodies"].get(name) != body:
            problems.append(f"{name}: the copy does not send what the repository sends to FilterMate Cloud")
    if copy["instructions"] or copy["skills"]:
        problems.append(f"instructions or skills left in words: {copy['instructions'] + copy['skills']}")
    if copy["descriptions"]:
        problems.append(f"{len(copy['descriptions'])} descriptions left in words, the first: "
                        + "; ".join(repr(text[:80]) for text in copy["descriptions"][:5]))
    texts = source["texts"]
    if copy["sizes"] != source["weights"]:
        problems.append("served_sizes.json does not say how long each text is where the model reads it")
    left = _left_in_words(build, texts)
    if left:
        problems += [f"{path} holds words of {', '.join(keys[:4])}{' and others' if len(keys) > 4 else ''}"
                     for path, keys in left.items()]
    if served_file is not None:
        try:
            held = json.loads(served_file.read_text(encoding="utf-8"))["texts"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            problems.append(f"{served_file} cannot be read: {exc}")
        else:
            missing = sorted(key for key in texts if held.get(key) != texts[key])
            if missing:
                problems.append(f"{served_file} lacks {len(missing)} of the texts (export them, then deploy): "
                                + ", ".join(missing[:5]))
    return problems


def publishable(tree: Path, served_file: Optional[Path] = None) -> List[str]:
    """What forbids a Python package of ``tree`` (PyPI, scripts/build_wheel.sh): the rules of the zip. A version
    uploaded cannot be taken back, so a tree in words, or that opens without an account, is never built."""
    if not (tree / SIZES).is_file():
        return [f"the texts of the agent are in words and the copy opens without an account: no {SIZES.as_posix()}"]
    return check(tree, served_file)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("build", help="the copy of the plugin about to be zipped (its folder filter_mate)")
    parser.add_argument("--served", help="the file of the texts the service holds (filtermate_cloud/agent_texts.json)")
    parser.add_argument("--publishable", action="store_true",
                        help="only check that a package may be built from this folder; nothing is written")
    parser.add_argument("--probe", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args(argv)
    build = Path(options.build).resolve()
    if options.probe:
        json.dump(probe(build), sys.stdout, ensure_ascii=False)
        return 0
    if options.publishable:
        try:
            problems = publishable(build, Path(options.served).resolve() if options.served else None)
        except SystemExit as exc:  # the copy is not of the version checked out here
            problems = [str(exc)]
        for problem in problems:
            print(f"  ERROR: {problem}", file=sys.stderr)
        if problems:
            print("Nothing built, nothing published. Build from a checkout of the public repository of the version, "
                  "filled by scripts/public_copy.py, with the commit of that same version checked out here "
                  "(docs/STANDALONE.md).", file=sys.stderr)
        return 1 if problems else 0
    if build == ROOT or not (build / "metadata.txt").exists():
        print(f"{build} is not a copy of the plugin to zip.", file=sys.stderr)
        return 2
    removed = leave_out(build)
    print(f"  {len(removed)} paths left in the repository: {', '.join(removed)}")
    print(f"  Private parts cut from {', '.join(cut_private_parts(build)) or 'no page'}")
    report = stub(build)
    named = sum(len(lines) for lines in report["python"].values())
    print(f"  {named} texts named in {len(report['python'])} Python files, {report['catalog']} in tool_catalog.json, "
          f"{len(report['skills'])} skills; {report['sizes']} sizes")
    for path, lines in report["python"].items():
        anywhere = [line for line, where, _reference in lines if where == "text"]
        print(f"    {path}: {len(lines)}" + (f" (out of a description, lines {anywhere})" if anywhere else ""))
    problems = check(build, Path(options.served).resolve() if options.served else None)
    for problem in problems:
        print(f"  ERROR: {problem}", file=sys.stderr)
    if problems:
        return 1
    print("  The copy sends FilterMate Cloud what the repository sends, and holds none of the texts in words.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
