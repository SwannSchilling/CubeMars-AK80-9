#!/usr/bin/env python3
"""Font-aware stdlib PDF text extractor for CID hex-string manuals."""
import re, zlib, sys

data = open(sys.argv[1], 'rb').read()

# ---------- collect objects: num -> raw body ----------
objects = {}
for m in re.finditer(rb'(\d+)\s+0\s+obj(.*?)endobj', data, re.S):
    objects[int(m.group(1))] = m.group(2)

def get_stream(objnum):
    body = objects.get(objnum, b'')
    m = re.search(rb'stream\r?\n(.*?)\r?\nendstream', body, re.S)
    if not m:
        m = re.search(rb'stream\r?\n(.*?)(?:\r?\n)?endstream', body, re.S)
    if not m:
        return None
    raw = m.group(1)
    try:
        return zlib.decompress(raw)
    except Exception:
        return raw

# ---------- parse CMaps: objnum -> {cid: str} ----------
def parse_cmap(cmap_bytes):
    cmap = {}
    for bm in re.finditer(rb'beginbfchar(.*?)endbfchar', cmap_bytes, re.S):
        for pm in re.finditer(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>', bm.group(1)):
            src = int(pm.group(1), 16)
            dst = bytes.fromhex(pm.group(2).decode()).decode('utf-16-be', errors='replace')
            cmap[src] = dst
    for bm in re.finditer(rb'beginbfrange(.*?)endbfrange', cmap_bytes, re.S):
        for pm in re.finditer(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(?:<([0-9A-Fa-f]+)>|\[(.*?)\])', bm.group(1), re.S):
            lo, hi = int(pm.group(1), 16), int(pm.group(2), 16)
            if pm.group(3) is not None:
                startord = ord(bytes.fromhex(pm.group(3).decode()).decode('utf-16-be', errors='replace')[0])
                for c in range(lo, hi + 1):
                    cmap[c] = chr(startord + c - lo)
            else:
                arr = re.findall(rb'<([0-9A-Fa-f]+)>', pm.group(4))
                for i, c in enumerate(range(lo, hi + 1)):
                    if i < len(arr):
                        cmap[c] = bytes.fromhex(arr[i].decode()).decode('utf-16-be', errors='replace')
    return cmap

cmap_by_obj = {}
for num in objects:
    s = get_stream(num)
    if s and (b'beginbfchar' in s or b'beginbfrange' in s):
        cmap_by_obj[num] = parse_cmap(s)

print(f'[info] {len(cmap_by_obj)} CMap objects', file=sys.stderr)

# ---------- font name -> CMap (via page resource dicts) ----------
def ref_of(body, key):
    m = re.search(key + rb'\s+(\d+)\s+0\s+R', body)
    return int(m.group(1)) if m else None

fontname_cmap = {}   # '/FT10' -> dict
for num, body in objects.items():
    if b'/Type /Font' not in body.replace(b'/Type /Font3D', b''):
        continue
    tu = ref_of(body, rb'/ToUnicode')
    if tu and tu in cmap_by_obj:
        # find BaseFont-ish key; we'll link via resources below
        fontname_cmap[num] = cmap_by_obj[tu]

# resources: fontdicts map names to font objnums
name2cmap = {}
for num, body in objects.items():
    m = re.search(rb'/Font\s*<<(.*?)>>', body, re.S)
    if not m:
        continue
    for fm in re.finditer(rb'/(FT\w+|F\d+|G\d+)\s+(\d+)\s+0\s+R', m.group(1)):
        fontnum = int(fm.group(2))
        if fontnum in fontname_cmap:
            name2cmap['/' + fm.group(1).decode()] = fontname_cmap[fontnum]

print(f'[info] {len(name2cmap)} font names linked', file=sys.stderr)

# ---------- pages in document order ----------
def kids(node, out):
    body = objects.get(node, b'')
    m = re.search(rb'/Kids\s*\[(.*?)\]', body, re.S)
    if m:
        for k in re.finditer(rb'(\d+)\s+0\s+R', m.group(1)):
            kids(int(k.group(1)), out)
    else:
        out.append(node)

pages = []
pm = re.search(rb'/Type\s*/Pages', data)
# find pages root object
for num, body in objects.items():
    if re.search(rb'/Type\s*/Pages', body) and b'/Kids' in body:
        kids(num, pages)
        break
# dedupe keep order
seen = set(); pages = [p for p in pages if not (p in seen or seen.add(p))]
print(f'[info] {len(pages)} pages', file=sys.stderr)

# ---------- extract text per page ----------
HEX_TJ = re.compile(rb'<([0-9A-Fa-f\s]+)>\s*Tj')
HEX_TJARR = re.compile(rb'\[(.*?)\]\s*TJ', re.S)
TF = re.compile(rb'/(FT\w+|F\d+|G\d+)\s+[\d.]+\s+Tf')
TDMOV = re.compile(rb'([\d.\-]+)\s+([\d.\-]+)\s+TD')
TM = re.compile(rb'([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+Tm')

def decode_hex(hx, cmap):
    hx = re.sub(rb'\s', b'', hx)
    if len(hx) % 2:
        hx += b'0'
    b = bytes.fromhex(hx.decode())
    out = []
    i = 0
    while i < len(b):
        if i + 1 < len(b):
            c2 = (b[i] << 8) | b[i+1]
            if cmap and c2 in cmap:
                out.append(cmap[c2]); i += 2; continue
            if c2 != 0:
                out.append(chr(c2)); i += 2; continue
        c1 = b[i]
        if cmap and c1 in cmap:
            out.append(cmap[c1]); i += 1; continue
        out.append(chr(c1) if 32 <= c1 < 0x7f else '')
        i += 1
    return ''.join(out)

page_texts = []
for pnum in pages:
    body = objects.get(pnum, b'')
    cm = re.search(rb'/Contents\s*(\d+)\s+0\s+R', body)
    if not cm:
        cm = re.search(rb'/Contents\s*\[(.*?)\]', body, re.S)
        if cm:
            refs = re.findall(rb'(\d+)\s+0\s+R', cm.group(1))
            content = b''
            for r in refs:
                c = get_stream(int(r))
                if c:
                    content += c + b'\n'
        else:
            page_texts.append(''); continue
    else:
        content = get_stream(int(cm.group(1)))
        if content is None:
            page_texts.append(''); continue
    cmap = None
    cur_font = None
    parts = []
    last_y = None
    pos = 0
    while pos < len(content):
        tfm = TF.search(content, pos)
        hexm = HEX_TJ.search(content, pos)
        tjarr = HEX_TJARR.search(content, pos)
        tdm = TDMOV.search(content, pos)
        tmm = TM.search(content, pos)
        cands = [x for x in (tfm, hexm, tjarr, tdm, tmm) if x]
        if not cands:
            break
        nxt = min(cands, key=lambda m: m.start())
        pos = nxt.end()
        if nxt is tfm:
            cur_font = '/' + tfm.group(1).decode()
            cmap = name2cmap.get(cur_font)
            continue
        if nxt is hexm:
            parts.append(decode_hex(nxt.group(1), cmap))
            continue
        if nxt is tjarr:
            for seg in re.finditer(rb'<([0-9A-Fa-f\s]+)>|\((?:\\.|[^()\\])*\)', nxt.group(1)):
                if seg.group(1) is not None:
                    parts.append(decode_hex(seg.group(1), cmap))
                else:
                    p = seg.group(0)[1:-1]
                    p = re.sub(rb'\\([()\\])', rb'\1', p)
                    parts.append(decode_hex(p, cmap))
            continue
        if nxt is tdm:
            dy = float(tdm.group(2))
            if dy < 0 or (last_y is not None and dy != 0):
                parts.append('\n')
            else:
                parts.append(' ')
            continue
        if nxt is tmm:
            y = float(nxt.group(6))
            if last_y is not None and abs(y - last_y) > 1.0:
                parts.append('\n')
            elif last_y is not None:
                parts.append(' ')
            last_y = y
            continue
    page_texts.append(''.join(parts))

text = '\n\n===== PAGE BREAK =====\n\n'.join(
    re.sub(r'[ \t]+\n', '\n', re.sub(r'\n{3,}', '\n\n', t)) for t in page_texts)
out = sys.argv[2] if len(sys.argv) > 2 else 'pdf_text.txt'
open(out, 'w', encoding='utf-8').write(text)
print(f'[info] wrote {out} ({len(text)} chars)', file=sys.stderr)
