#!/usr/bin/env python3
import argparse
import difflib
import glob
import pathlib
import re

C_INTPTR_USE = "      USE, INTRINSIC :: ISO_C_BINDING, ONLY : C_INTPTR_T\n"

UNIT_HDR_RE = re.compile(
    r"^[ \t]*(?:(?:INTEGER|REAL|DOUBLE[ \t]+PRECISION|LOGICAL|COMPLEX"
    r"|CHARACTER(?:\*[^\s,]+)?)[ \t]+)?"
    r"(PROGRAM|SUBROUTINE|FUNCTION)[ \t]+([A-Za-z_][A-Za-z0-9_]*)\b",
    re.IGNORECASE,
)
CONT_RE = re.compile(r"^     [^ 0]")
COMMENT_RE = re.compile(r"^(?:[Cc*!]|[ \t]*$)")
IMPLICIT_RE = re.compile(r"^[ \t]*IMPLICIT\b", re.IGNORECASE)
INCLUDE_DSIOF_RE = re.compile(
    r"^[ \t]*INCLUDE[ \t]+['\"]DSIOF\.COM['\"][^\n]*$",
    re.IGNORECASE,
)
END_RE = re.compile(r"^[ \t]*END(?:[ \t]+(?:PROGRAM|SUBROUTINE|FUNCTION)\b)?[ \t]*$", re.IGNORECASE)
VAX_HEX_RE = re.compile(r"'([0-9A-Fa-f]+)'[Xx]")


def split_units(lines: list[str]) -> list[tuple[int, int]]:
    units: list[tuple[int, int]] = []
    start = None
    for idx, line in enumerate(lines):
        if start is None:
            if UNIT_HDR_RE.match(line):
                start = idx
        else:
            if END_RE.match(line):
                units.append((start, idx + 1))
                start = None
    if start is not None:
        units.append((start, len(lines)))
    return units


def header_end(lines: list[str], start: int, end: int) -> int:
    pos = start + 1
    while pos < end and CONT_RE.match(lines[pos]):
        pos += 1
    return pos


def strip_code_only(unit_lines: list[str]) -> str:
    kept = []
    for ln in unit_lines:
        if ln and ln[0] in "Cc*!":
            continue
        code = ln.split("!", 1)[0]
        kept.append(code)
    return "".join(kept)


def patch_unit(unit_lines: list[str], rel_path: str) -> list[str]:
    out = list(unit_lines)
    code_blob = strip_code_only(out)

    if rel_path == "mds/nastrn.f":
        out = [
            re.sub(
                r"^([ \t]*DO[ \t]+20[ \t]+I[ \t]*=[ \t]*1[ \t]*,[ \t]*)90\b",
                r"\g<1>89",
                ln,
                flags=re.IGNORECASE,
            )
            for ln in out
        ]

    has_dsiof = any(INCLUDE_DSIOF_RE.match(ln) for ln in out)
    if has_dsiof:
        dsiof_idx = next(i for i, ln in enumerate(out) if INCLUDE_DSIOF_RE.match(ln))
        dsiof_line = out.pop(dsiof_idx)
        ins = header_end(out, 0, len(out))
        out.insert(ins, dsiof_line)
        code_blob = strip_code_only(out)

    calls_locfx = bool(re.search(r"\bLOCFX\s*\(", code_blob, re.IGNORECASE))
    is_locfx_def = bool(re.match(r"^[ \t]*FUNCTION[ \t]+LOCFX\b", out[0], re.IGNORECASE))
    if not calls_locfx or is_locfx_def:
        return out

    extra_vars = ["LOCFX"]
    if rel_path == "mds/qopen.f":
        extra_vars.append("LOCBUF")
    elif rel_path == "mds/dbmfdp.f":
        extra_vars.append("IBASE")

    missing_vars = [
        v
        for v in extra_vars
        if not re.search(
            rf"INTEGER\s*\(\s*KIND\s*=\s*C_INTPTR_T\s*\)[^\n]*\b{v}\b",
            code_blob,
            re.IGNORECASE,
        )
    ]
    if not missing_vars:
        return out

    decl_line = f"      INTEGER(KIND=C_INTPTR_T) {', '.join(missing_vars)}\n"

    if has_dsiof:
        dsiof_idx = next(i for i, ln in enumerate(out) if INCLUDE_DSIOF_RE.match(ln))
        ins = dsiof_idx + 1
        while ins < len(out) and (INCLUDE_DSIOF_RE.match(out[ins]) or IMPLICIT_RE.match(out[ins])):
            ins += 1
        out.insert(ins, decl_line)
        return out

    ins_use = header_end(out, 0, len(out))
    has_use = bool(re.search(r"\bISO_C_BINDING\b", code_blob, re.IGNORECASE))
    if not has_use:
        out.insert(ins_use, C_INTPTR_USE)

    ins_decl = header_end(out, 0, len(out))
    while ins_decl < len(out):
        ln = out[ins_decl]
        if (
            COMMENT_RE.match(ln)
            or "ISO_C_BINDING" in ln.upper()
            or IMPLICIT_RE.match(ln)
        ):
            ins_decl += 1
            continue
        break
    out.insert(ins_decl, decl_line)
    return out


def transform_file(path: pathlib.Path) -> tuple[str, str]:
    rel = path.as_posix()
    raw = path.read_text(encoding="latin-1")
    norm = raw.replace("\r\n", "\n").replace("\r", "\n")
    if path.suffix.lower() == ".f":
        norm = VAX_HEX_RE.sub(r"Z'\1'", norm)
        lines = norm.splitlines(keepends=True)
        units = split_units(lines)
        if units:
            rebuilt: list[str] = []
            cursor = 0
            for u_start, u_end in units:
                rebuilt.extend(lines[cursor:u_start])
                rebuilt.extend(patch_unit(lines[u_start:u_end], rel))
                cursor = u_end
            rebuilt.extend(lines[cursor:])
            norm = "".join(rebuilt)
    return raw, norm


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Normalize CRLF/hex literals and patch all LOCFX/DSIOF callers."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write changes in place (default prints unified diffs only).",
    )
    args = parser.parse_args()

    files = sorted(
        pathlib.Path(p)
        for pattern in ("mds/*.f", "mds/*.COM", "mis/*.f", "mis/*.COM")
        for p in glob.glob(pattern)
    )
    changed = 0
    for path in files:
        orig, updated = transform_file(path)
        if orig == updated:
            continue
        changed += 1
        rel = path.as_posix()
        diff = "".join(
            difflib.unified_diff(
                orig.splitlines(keepends=True),
                updated.splitlines(keepends=True),
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
            )
        )
        print(diff, end="")
        if args.apply:
            path.write_text(updated, encoding="latin-1")

    print(f"# files with changes: {changed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
