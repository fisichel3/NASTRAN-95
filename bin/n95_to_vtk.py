#!/usr/bin/env python3
import math
import re
import sys

VTK_CELL_TYPES = {
    "CBAR": 3,    # VTK_LINE
    "CROD": 3,    # VTK_LINE
    "CTRIA3": 5,  # VTK_TRIANGLE
    "CQUAD4": 9,  # VTK_QUAD
    "CTETRA": 10, # VTK_TETRA
    "CHEXA": 12,  # VTK_HEXAHEDRON
    "CPENTA": 13, # VTK_WEDGE
}

def parse_nastran_float(s):
    s = s.strip()
    if not s:
        return 0.0
    m = re.match(r"^([+-]?\d*\.?\d+)([+-]\d+)$", s)
    if m:
        return float(f"{m.group(1)}e{m.group(2)}")
    return float(s)

def fields8(line):
    line = line.rstrip("\r\n").ljust(80)
    return [line[i:i+8] for i in range(0, 80, 8)]

def read_inp(inp_path):
    nodes = {}
    elements = []
    with open(inp_path, "r") as f:
        lines = f.readlines()

    i = 0
    in_bulk = False
    while i < len(lines):
        raw = lines[i]
        i += 1
        if raw.strip().startswith("$") or not raw.strip():
            continue
        if not in_bulk:
            if "BEGIN BULK" in raw.upper():
                in_bulk = True
            continue
        if raw.strip().upper().startswith("ENDDATA"):
            break

        f = fields8(raw)
        card = f[0].strip().upper()
        if card == "GRID":
            nid = int(f[1])
            x = parse_nastran_float(f[3])
            y = parse_nastran_float(f[4])
            z = parse_nastran_float(f[5])
            nodes[nid] = (x, y, z)
        elif card in ("CTRIA3", "CQUAD4", "CTETRA", "CPENTA", "CBAR", "CROD"):
            n_req = {"CBAR": 2, "CROD": 2, "CTRIA3": 3, "CQUAD4": 4, "CTETRA": 4, "CPENTA": 6}[card]
            conn = [int(f[3 + k]) for k in range(n_req)]
            elements.append((card, conn))
        elif card == "CHEXA":
            conn = [int(f[3 + k]) for k in range(6)]
            if i < len(lines):
                f2 = fields8(lines[i])
                i += 1
                conn.extend([int(f2[1]), int(f2[2])])
            elements.append((card, conn))
    return nodes, elements

def read_out_displacements(out_path):
    disp = {}
    in_disp = False
    with open(out_path, "r", errors="replace") as f:
        for line in f:
            if "D I S P L A C E M E N T   V E C T O R" in line:
                in_disp = True
                continue
            if in_disp:
                if "PAGE" in line or "* * * END OF JOB * * *" in line:
                    in_disp = False
                    continue
                parts = line.split()
                # Format: POINT_ID TYPE T1 T2 T3 R1 R2 R3
                if len(parts) >= 5 and parts[0].isdigit() and parts[1] in ("G", "S"):
                    nid = int(parts[0])
                    try:
                        dx, dy, dz = float(parts[2]), float(parts[3]), float(parts[4])
                        disp[nid] = (dx, dy, dz)
                    except ValueError:
                        pass
    return disp

def write_vtk(vtk_path, nodes, elements, disp):
    sorted_nids = sorted(nodes.keys())
    nid_to_idx = {nid: idx for idx, nid in enumerate(sorted_nids)}

    valid_elems = []
    for card, conn in elements:
        if all(n in nid_to_idx for n in conn):
            valid_elems.append((card, [nid_to_idx[n] for n in conn]))

    total_cell_ints = sum(1 + len(c) for _, c in valid_elems)

    with open(vtk_path, "w") as out:
        out.write("# vtk DataFile Version 3.0\n")
        out.write("NASTRAN-95 Results\n")
        out.write("ASCII\n")
        out.write("DATASET UNSTRUCTURED_GRID\n")
        out.write(f"POINTS {len(sorted_nids)} float\n")
        for nid in sorted_nids:
            x, y, z = nodes[nid]
            out.write(f"{x:.8e} {y:.8e} {z:.8e}\n")

        out.write(f"\nCELLS {len(valid_elems)} {total_cell_ints}\n")
        for _, conn in valid_elems:
            out.write(f"{len(conn)} " + " ".join(str(c) for c in conn) + "\n")

        out.write(f"\nCELL_TYPES {len(valid_elems)}\n")
        for card, _ in valid_elems:
            out.write(f"{VTK_CELL_TYPES[card]}\n")

        out.write(f"\nPOINT_DATA {len(sorted_nids)}\n")
        out.write("VECTORS DISPLACEMENT float\n")
        for nid in sorted_nids:
            dx, dy, dz = disp.get(nid, (0.0, 0.0, 0.0))
            out.write(f"{dx:.8e} {dy:.8e} {dz:.8e}\n")

        out.write("\nSCALARS DISP_MAG float 1\n")
        out.write("LOOKUP_TABLE default\n")
        for nid in sorted_nids:
            dx, dy, dz = disp.get(nid, (0.0, 0.0, 0.0))
            out.write(f"{math.sqrt(dx*dx + dy*dy + dz*dz):.8e}\n")

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: n95_to_vtk.py <input.inp> <output.out> [result.vtk]")
        sys.exit(1)
    inp_f, out_f = sys.argv[1], sys.argv[2]
    vtk_f = sys.argv[3] if len(sys.argv) > 3 else os.path.splitext(inp_f)[0] + ".vtk"
    nodes, elems = read_inp(inp_f)
    disp = read_out_displacements(out_f)
    write_vtk(vtk_f, nodes, elems, disp)
    print(f"Wrote {vtk_f} ({len(nodes)} nodes, {len(elems)} elements, {len(disp)} displacement vectors)")
