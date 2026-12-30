#!/usr/bin/env python3
"""Explicit, offline tool-output compaction with byte-preserving recovery.

This is not a model proxy and does not modify conversation history.  It runs
only when explicitly invoked.  Use raw output for full reviews and exact edits.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import uuid

DEFAULT_THRESHOLD = 16_000
DEFAULT_MAX_CHARS = 12_000
MAX_ORIGINAL_BYTES = 64 * 1024 * 1024
STORE_DIR = Path(".lean-dev") / "originals"
DEFAULT_MAX_ARTIFACTS = 50
ERROR_RE = re.compile(
    r"(?i)(?:\bfatal\b|\berror\b|\bexception\b|\bfailed\b|\bfailure\b|"
    r"\bassertionerror\b|\btraceback\b|^\s*(?:FAILED|ERROR)\b|"
    r"^\s*E\s+|^\s*>\s+|^[^\n]*:\d+:\d+:\s*error\b)"
)
STACK_RE = re.compile(r"^\s*(?:File \".*\", line \d+|at .+\(.+:\d+\)|Caused by:)")


def find_important_lines(lines: list[str]) -> set[int]:
    selected = {i for i, line in enumerate(lines) if ERROR_RE.search(line)}
    selected.update(i for i, line in enumerate(lines) if STACK_RE.search(line))
    # A stack belongs to its adjacent error/context. Never classify by a
    # single terminal "failed" summary line.
    expanded = set(selected)
    for i in selected:
        expanded.update(range(max(0, i - 2), min(len(lines), i + 4)))
    return expanded


def group_ranges(indices: set[int]) -> list[tuple[int, int]]:
    """Return inclusive, zero-based ranges from a set of indices."""
    if not indices:
        return []
    ordered = sorted(indices)
    groups = []
    start = previous = ordered[0]
    for current in ordered[1:]:
        if current == previous + 1:
            previous = current
        else:
            groups.append((start, previous))
            start = previous = current
    groups.append((start, previous))
    return groups


def line_chunks(
    lines: list[str], important: set[int], head: int, tail: int
) -> list[tuple[int, int, str]]:
    count = len(lines)
    selected = set(range(min(head, count)))
    selected.update(range(max(0, count - tail), count))
    selected.update(important)
    chunks = []
    previous_end = 0
    for start, end in group_ranges(selected):
        if start > previous_end:
            chunks.append(
                (previous_end, start, f"... [omitted original lines {previous_end + 1}-{start}] ...")
            )
        chunks.append((start, end + 1, "\n".join(lines[start : end + 1])))
        previous_end = end + 1
    return chunks


def truncate_chunks(
    chunks: list[tuple[int, int, str]], max_chars: int, important: set[int]
) -> tuple[list[tuple[int, int, str]], bool]:
    """Bound ordinary context while retaining every selected diagnostic line."""
    budget = max(1_000, max_chars - 160)

    def size(items: list[tuple[int, int, str]]) -> int:
        return sum(len(text) + 1 for _, _, text in items)

    reduced = []
    for start, end, text in chunks:
        if text.startswith("... [") or text.startswith("[original lines "):
            reduced.append((start, end, text))
            continue
        selected = [i for i in range(start, end) if i in important]
        if not selected:
            reduced.append((start, end, text))
            continue
        source = CHUNK_LINES[(start, end)]
        pieces = []
        previous = start
        for index in selected:
            if index > previous:
                pieces.append(f"... [omitted original lines {previous + 1}-{index}] ...")
            pieces.append(source[index - start])
            previous = index + 1
        if previous < end:
            pieces.append(f"... [omitted original lines {previous + 1}-{end}] ...")
        reduced.append((start, end, "\n".join(pieces)))

    # Retain complete diagnostic chunks. Only ordinary head/tail context is
    # shortened. If a single ordinary line is huge, show its edges, not a
    # useless omission marker that hides all content.
    protected = [(i, len(text) + 1) for i, (start, end, text) in enumerate(reduced)
                 if any(start <= line < end for line in important)]
    protected_size = sum(length for _, length in protected)
    ordinary_budget = max(200, budget - protected_size)
    ordinary_count = len(reduced) - len(protected)
    per_chunk = max(120, ordinary_budget // max(1, ordinary_count))
    result = []
    for start, end, text in reduced:
        is_protected = any(start <= line < end for line in important)
        if is_protected or len(text) <= per_chunk:
            result.append((start, end, text))
            continue
        if text.startswith("... ["):
            continue
        marker = f"\n... [truncated original lines {start + 1}-{end}; retrieve original] ...\n"
        remaining = max(40, per_chunk - len(marker))
        result.append((start, end, text[: remaining // 2] + marker + text[-remaining // 2 :]))
    return result, size(result) > budget


CHUNK_LINES: dict[tuple[int, int], list[str]] = {}


def render_lines(lines: list[str], important: set[int], max_chars: int) -> str:
    chunks = line_chunks(lines, important, head=12, tail=12)
    global CHUNK_LINES
    CHUNK_LINES = {(start, end): lines[start:end] for start, end, _ in chunks}
    chunks, _ = truncate_chunks(chunks, max_chars, important)
    return "\n".join(text for _, _, text in chunks)


def render_lines(lines: list[str], important: set[int], max_chars: int) -> str:
    chunks = line_chunks(lines, important, head=12, tail=12)
    chunks, _ = truncate_chunks(chunks, max_chars, important)
    return "\n".join(text for _, _, text in chunks)


def render_log(lines: list[str], direct: set[int], context: set[int], max_chars: int) -> str:
    # Retain original indices even when repeated lines collapse.
    important = direct
    kept: list[tuple[int, str]] = []
    repeats: list[tuple[int, str, int]] = []
    i = 0
    while i < len(lines):
        j = i + 1
        while j < len(lines) and lines[j] == lines[i]:
            j += 1
        if j - i >= 4 and not any(index in important for index in range(i, j)):
            repeats.append((i, lines[i], j - i))
        else:
            kept.extend((index, lines[index]) for index in range(i, j))
        i = j
    collapsed = [line for _, line in kept]
    selected = find_important_lines(collapsed) | {
        index for index, (original_index, _) in enumerate(kept) if original_index in context
    }
    chunks = line_chunks(collapsed, selected, head=12, tail=12)
    global CHUNK_LINES
    CHUNK_LINES = {(start, end): collapsed[start:end] for start, end, _ in chunks}
    chunks, _ = truncate_chunks(chunks, max_chars, selected)
    for original_start, line, count in repeats:
        chunks.append((original_start, original_start + count, f"[repeated original lines {original_start + 1}-{original_start + count}, {count} times] {line}"))
    chunks.sort(key=lambda item: item[0])
    return "\n".join(text for _, _, text in chunks)


def json_outline(value: object, query: str, depth: int = 0) -> object:
    if isinstance(value, dict):
        if query:
            direct = {key: item for key, item in value.items()
                      if query.casefold() in key.casefold() or
                      (not isinstance(item, (dict, list)) and query.casefold() in str(item).casefold())}
            if direct:
                return {"matching_object": value}
        result: dict[str, object] = {}
        for key, item in value.items():
            if not query:
                result[key] = json_outline(item, "", depth + 1)
            else:
                child = json_outline(item, query, depth + 1)
                if child is not None:
                    result[key] = child
        return result or None
    if isinstance(value, list):
        if query:
            matches = []
            for index, item in enumerate(value):
                child = json_outline(item, query, depth + 1)
                if child is not None:
                    matches.append({"index": index, "value": child})
            if not matches:
                return None
            return {"array_length": len(value), "matching_items": matches}
        if len(value) <= 5:
            return [json_outline(item, "", depth + 1) for item in value]
        return {
            "array_length": len(value),
            "first_items": [json_outline(item, "", depth + 1) for item in value[:3]],
            "omitted_items": len(value) - 3,
        }
    if query:
        return value if query.casefold() in str(value).casefold() else None
    if depth >= 5:
        return f"<nested {type(value).__name__}; retrieve original>"
    return value


def compact_text(text: str, kind: str, query: str, max_chars: int) -> str:
    if kind == "diff":
        return render_lines(text.splitlines(), set(), max_chars)
    if kind == "json":
        try:
            outline = json_outline(json.loads(text), query)
            rendered = json.dumps(outline, ensure_ascii=False, indent=2)
            return render_lines(rendered.splitlines(), set(), max_chars)
        except (json.JSONDecodeError, RecursionError):
            # Malformed/partial JSON is treated as text; never hide parse errors.
            pass
    lines = text.splitlines()
    direct = {
        i for i, line in enumerate(lines) if ERROR_RE.search(line) or STACK_RE.search(line)
    }
    important = find_important_lines(lines)
    if query:
        needles = [part for part in shlex.split(query) if part]
        for i, line in enumerate(lines):
            if all(needle.casefold() in line.casefold() for needle in needles):
                direct.add(i)
                important.update(range(max(0, i - 3), min(len(lines), i + 4)))
    if kind == "log":
        return render_log(lines, direct, important, max_chars)
    return render_lines(lines, important, max_chars)


def write_artifact(root: Path, data: bytes) -> tuple[str, Path]:
    directory = root.resolve() / STORE_DIR
    directory.mkdir(parents=True, exist_ok=True)
    if directory.is_symlink():
        raise ValueError(f"Artifact directory must not be a symlink: {directory}")
    artifact_id = str(uuid.uuid4())
    path = directory / f"{artifact_id}.txt"
    # Exclusive creation avoids overwriting an existing artifact. The random ID
    # is not accepted as a path during retrieval.
    with path.open("xb") as handle:
        handle.write(data)
    prune_artifacts(directory)
    return artifact_id, path


def prune_artifacts(directory: Path) -> None:
    """Keep at most LEAN_DEV_MAX_ARTIFACTS originals (default 50).

    Originals can contain sensitive logs, so retention is bounded and the
    oldest files are removed first. Set the env var to 0 to disable pruning.
    """
    try:
        limit = int(os.environ.get("LEAN_DEV_MAX_ARTIFACTS", DEFAULT_MAX_ARTIFACTS))
    except ValueError:
        limit = DEFAULT_MAX_ARTIFACTS
    if limit <= 0:
        return
    files = sorted(
        (p for p in directory.glob("*.txt") if p.is_file() and not p.is_symlink()),
        key=lambda p: p.stat().st_mtime,
    )
    for stale in files[: max(0, len(files) - limit)]:
        stale.unlink(missing_ok=True)


def retrieve_artifact(root: Path, artifact_id: str) -> bytes:
    try:
        uuid.UUID(artifact_id)
    except ValueError as exc:
        raise ValueError("Invalid artifact ID") from exc
    directory = (root.resolve() / STORE_DIR).resolve()
    path = (directory / f"{artifact_id}.txt").resolve()
    if path.parent != directory or directory.is_symlink() or path.is_symlink():
        raise ValueError("Unsafe artifact path")
    return path.read_bytes()


def output_view(
    data: bytes, kind: str, query: str, max_chars: int, root: Path, threshold: int
) -> str:
    if len(data) > MAX_ORIGINAL_BYTES:
        raise ValueError(f"Input exceeds {MAX_ORIGINAL_BYTES} bytes; use native filtering first")
    text = data.decode("utf-8", errors="replace")
    if len(data) <= threshold:
        return text
    artifact_id, path = write_artifact(root, data)
    view = compact_text(text, kind, query, max_chars)
    omitted = len(text) - len(view)
    header = [
        "## lean-dev output view",
        f"Original: {len(data)} bytes; view: {len(view.encode('utf-8'))} bytes (not token counts).",
        f"Artifact: {artifact_id}",
        "The original is preserved; this view may omit information needed for review or exact edits.",
        f"Retrieve all: python scripts/lean_output.py retrieve --id {artifact_id} --root .",
        "Retrieve lines: add --start N --end M to the retrieve command.",
        f"Local original: {path}",
        "",
    ]
    if omitted <= 0:
        header.append("No smaller safe view was found; original content follows.")
    return "\n".join(header) + view


def run_command(args: argparse.Namespace) -> int:
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        raise ValueError("run requires a command after --")
    # No shell=True: arguments are passed directly to the requested executable.
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    for data, kind, stream in (
        (result.stdout, args.type, sys.stdout),
        (result.stderr, "log", sys.stderr),
    ):
        if not data:
            continue
        if len(data) > MAX_ORIGINAL_BYTES:
            artifact_id, path = write_artifact(args.root, data)
            stream.write(
                f"Output exceeded {MAX_ORIGINAL_BYTES} bytes; not parsed. "
                f"Artifact {artifact_id}: {path}\n"
            )
        else:
            stream.write(output_view(data, kind, args.query, args.max_chars, args.root, args.threshold))
        if stream is sys.stdout:
            stream.flush()
    return result.returncode


def compress_file(args: argparse.Namespace) -> int:
    path = args.file.resolve()
    if path.stat().st_size > MAX_ORIGINAL_BYTES:
        raise ValueError(f"Input exceeds {MAX_ORIGINAL_BYTES} bytes; use native filtering first")
    data = path.read_bytes()
    sys.stdout.write(output_view(data, args.type, args.query, args.max_chars, args.root, args.threshold))
    return 0


def retrieve_file(args: argparse.Namespace) -> int:
    if (args.start is None) != (args.end is None):
        raise ValueError("--start and --end must be supplied together")
    data = retrieve_artifact(args.root, args.id)
    if args.start is not None:
        if args.start < 1 or args.end < args.start:
            raise ValueError("Expected 1 <= start <= end")
        # splitlines(keepends=True) ensures exact original bytes when decoding
        # is valid UTF-8. Invalid input is replaced explicitly, not silently.
        text = data.decode("utf-8", errors="strict")
        selected = "".join(text.splitlines(keepends=True)[args.start - 1 : args.end])
        data = selected.encode("utf-8")
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Explicit output compaction with byte-preserving originals. Not for full reviews."
    )
    subparsers = parser.add_subparsers(dest="action", required=True)

    def shared(subparser: argparse.ArgumentParser) -> None:
        subparser.add_argument("--type", choices=["auto", "log", "json", "diff"], default="auto")
        subparser.add_argument("--query", default="", help="Whitespace-separated required terms")
        subparser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
        subparser.add_argument("--threshold", type=int, default=DEFAULT_THRESHOLD)
        subparser.add_argument("--root", type=Path, default=Path.cwd(), help="Project root for originals")

    run = subparsers.add_parser("run", help="Run a command and compact only large stdout/stderr")
    shared(run)
    run.add_argument("command", nargs=argparse.REMAINDER, help="Command after --; no shell parsing")
    run.set_defaults(func=run_command)

    compress = subparsers.add_parser("compress", help="Compact a UTF-8 output file")
    shared(compress)
    compress.add_argument("--file", type=Path, required=True)
    compress.set_defaults(func=compress_file)

    retrieve = subparsers.add_parser("retrieve", help="Recover an artifact, or an inclusive line range")
    retrieve.add_argument("--id", required=True)
    retrieve.add_argument("--root", type=Path, default=Path.cwd())
    retrieve.add_argument("--start", type=int)
    retrieve.add_argument("--end", type=int)
    retrieve.set_defaults(func=retrieve_file)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if hasattr(args, "max_chars") and args.max_chars < 1_000:
        parser.error("--max-chars must be at least 1000")
    if hasattr(args, "threshold") and args.threshold < 0:
        parser.error("--threshold must be non-negative")
    if getattr(args, "type", "") == "auto":
        if args.action == "run":
            args.type = "log"
        else:
            suffix = args.file.suffix.casefold()
            args.type = "json" if suffix == ".json" else "diff" if suffix in {".diff", ".patch"} else "log"
    try:
        return args.func(args)
    except (OSError, ValueError, UnicodeError) as exc:
        print(f"lean-dev: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
