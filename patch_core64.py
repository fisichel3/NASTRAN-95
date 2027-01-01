#!/usr/bin/env python3
import argparse
import difflib
import pathlib
import re
import sys

C_INTPTR_USE = "      USE, INTRINSIC :: ISO_C_BINDING, ONLY : C_INTPTR_T\n"

DBM_REPLACEMENT = (
    "        INTEGER(KIND=C_INTPTR_T) IDBBAS, IDBADR, IBASBF\n"
    "        COMMON /DBM   / IDBFRE, IDBDIR, INDBAS, INDCLR, INDCBP\n"
    "     *,                 NBLOCK, LENALC, IOCODE, IFILEX, NAME,   MAXALC\n"
    "     *,                 MAXBLK, MAXDSK, IDBLEN, INDDIR\n"
    "     *,                 NUMOPN, NUMCLS, NUMWRI, NUMREA, LENOPC\n"
    "     *,                 IDBBAS, IDBADR, IBASBF\n"
)


def patch_dsiof(text: str, path: pathlib.Path) -> str:
    if "ISO_C_BINDING" not in text:
        text = C_INTPTR_USE + text

    pat = re.compile(
        r"^[ \t]*COMMON[ \t]*/[ \t]*DBM[ \t]*/[^\n]*\n"
        r"(?:^     [*&1-9+][^\n]*\n)*",
        re.MULTILINE | re.IGNORECASE,
    )
    m = pat.search(text)
    if not m:
        raise RuntimeError(f"Could not find COMMON /DBM/ block in {path}")
    return text[: m.start()] + DBM_REPLACEMENT + text[m.end() :]


def patch_mapfns(text: str, path: pathlib.Path) -> str:
    if re.search(r"^\s*FUNCTION\s+LOCFX\b", text, re.MULTILINE | re.IGNORECASE):
        return text

    entry_pat = re.compile(
        r"^[ \t]*ENTRY[ \t]+LOCFX[ \t]*\([ \t]*I[ \t]*\)[ \t]*\n"
        r"(?:^[Cc*!][^\n]*\n)*"
        r"^[ \t]*K[ \t]*=[ \t]*LQRO[ \t]*/[ \t]*1000[ \t]*\n"
        r"^[ \t]*LOCFX[ \t]*=[ \t]*LOC[ \t]*\([ \t]*I[ \t]*\)[ \t]*/[ \t]*K[ \t]*\n"
        r"^[ \t]*RETURN[ \t]*\n"
        r"(?:^[Cc*!][^\n]*\n)?",
        re.MULTILINE | re.IGNORECASE,
    )
    m = entry_pat.search(text)
    if not m:
        raise RuntimeError(f"Could not find ENTRY LOCFX block in {path}")

    text = text[: m.start()] + text[m.end() :]
    if not text.endswith("\n"):
        text += "\n"

    locfx_func = (
        "      FUNCTION LOCFX (I)\n"
        + C_INTPTR_USE
        + "      INTEGER(KIND=C_INTPTR_T) LOCFX\n"
        + "      COMMON /MACHIN/ M(3), LQRO\n"
        + "      K = LQRO/1000\n"
        + "      LOCFX = LOC(I) / INT(K, C_INTPTR_T)\n"
        + "      RETURN\n"
        + "      END\n"
    )
    return text + locfx_func


def patch_nastrn(text: str, path: pathlib.Path) -> str:
    if "ISO_C_BINDING" not in text:
        hdr = re.compile(
            r"(^[ \t]*PROGRAM[ \t]+NASTRN[^\n]*\n)",
            re.MULTILINE | re.IGNORECASE,
        )
        text, n = hdr.subn(
            r"\1"
            + C_INTPTR_USE
            + "      INTEGER(KIND=C_INTPTR_T) LOCFX, LASTAD\n"
            + "      INTEGER(KIND=C_INTPTR_T) IDBBAS, IDBADR, IBASBF\n",
            text,
            count=1,
        )
        if n != 1:
            raise RuntimeError(f"Could not find PROGRAM NASTRN header in {path}")

    dbm_pat = re.compile(
        r"^[ \t]*COMMON[ \t]*/[ \t]*DBM[ \t]*/[^\n]*\n"
        r"(?:^     [*&1-9+][^\n]*\n)*",
        re.MULTILINE | re.IGNORECASE,
    )
    nastrn_dbm = (
        "      COMMON / DBM    / IDBFRE, IDBDIR, INDBAS, INDCLR, INDCBP\n"
        "     &,                 NBLOCK, LENALC, IOCODE, IFILEX, NAME,   MAXALC\n"
        "     &,                 MAXBLK, MAXDSK, IDBLEN, INDDIR\n"
        "     &,                 NUMOPN, NUMCLS, NUMWRI, NUMREA, LENOPC\n"
        "     &,                 IDBBAS, IDBADR, IBASBF\n"
    )
    m = dbm_pat.search(text)
    if not m:
        raise RuntimeError(f"Could not find inline COMMON /DBM/ in {path}")
    return text[: m.start()] + nastrn_dbm + text[m.end() :]


def patch_korsz(text: str, path: pathlib.Path) -> str:
    if "ISO_C_BINDING" not in text:
        hdr = re.compile(
            r"(^[ \t]*(?:INTEGER[ \t]+)?FUNCTION[ \t]+KORSZ[^\n]*\n)",
            re.MULTILINE | re.IGNORECASE,
        )
        text, n = hdr.subn(
            r"\1"
            + C_INTPTR_USE
            + "      INTEGER(KIND=C_INTPTR_T) LOCFX, LASTAD\n",
            text,
            count=1,
        )
        if n != 1:
            raise RuntimeError(f"Could not find FUNCTION KORSZ header in {path}")

    expr_pat = re.compile(
        r"^([ \t]*KORSZ[ \t]*=[ \t]*)LASTAD[ \t]*-[ \t]*LOCFX\([ \t]*I[ \t]*\)[ \t]*\+[ \t]*1",
        re.MULTILINE | re.IGNORECASE,
    )
    text = expr_pat.sub(r"\1INT(LASTAD - LOCFX(I)) + 1", text, count=1)
    return text


def patch_comb2(text: str, path: pathlib.Path) -> str:
    bad = "' FOR SUBSTRUCTURE ,2A4,28H HAS INCOMPATIBLE DIMENSIONS'"
    good = "' FOR SUBSTRUCTURE ',2A4,' HAS INCOMPATIBLE DIMENSIONS'"
    if bad in text:
        return text.replace(bad, good, 1)
    if good in text:
        return text
    raise RuntimeError(f"Could not find format 6304 string in {path}")


TARGETS = [
    ("mds/DSIOF.COM", patch_dsiof),
    ("mis/DSIOF.COM", patch_dsiof),
    ("mds/mapfns.f", patch_mapfns),
    ("mds/nastrn.f", patch_nastrn),
    ("mis/korsz.f", patch_korsz),
    ("mis/comb2.f", patch_comb2),
]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Preview or apply core 64-bit NASTRAN-95 patches."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write patched files in place (default is dry-run diff only).",
    )
    args = parser.parse_args()

    for rel, fn in TARGETS:
        path = pathlib.Path(rel)
        if not path.is_file():
            print(f"ERROR: missing {path}", file=sys.stderr)
            return 1

        orig = path.read_text(encoding="latin-1").replace("\r\n", "\n")
        updated = fn(orig, path)
        diff = "".join(
            difflib.unified_diff(
                orig.splitlines(keepends=True),
                updated.splitlines(keepends=True),
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
            )
        )
        if diff:
            print(diff, end="")
            if args.apply:
                path.write_text(updated, encoding="latin-1")
        else:
            print(f"# no changes needed: {rel}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
