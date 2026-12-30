"""Small server-side SVG charts (no JavaScript or outside libraries): grouped bars with an optional line, with values on top."""
from django.utils.html import escape
from django.utils.safestring import mark_safe


def _nice_max(v):
    for step in (10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000, 1000000, 2000000, 5000000, 10000000):
        if v <= step * 4:
            return step * 4 if step * 4 >= v else v
    return v


def chart(labels, bars, line=None, fixed_max=None, height=280, fmt='{:.0f}', unit=''):
    """labels: x labels. bars: [(name, [values or None], colour)]. line: (name, [values], colour) drawn over the bars (may be negative)."""
    n = max(len(labels), 1)
    allv = [v for _, vals, _ in bars for v in vals if v is not None] + ([v for v in line[1] if v is not None] if line else [])
    hi = fixed_max or _nice_max(max([0] + allv))
    lo = min([0] + allv) if not fixed_max else 0
    if lo < 0:
        lo = -_nice_max(-lo)
    span = (hi - lo) or 1
    left, right, top, bottom = 58, 12, 16, 78
    group = max(46, 18 * len(bars) + 14)
    width = left + right + group * n
    ph = height - top - bottom
    y = lambda v: top + ph * (1 - (v - lo) / span)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" style="max-width:none;font-family:inherit">']
    for i in range(5):
        v = lo + span * i / 4
        out.append(f'<line x1="{left}" x2="{width - right}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="#e2e8f0"/>'
                   f'<text x="{left - 6}" y="{y(v) + 4:.1f}" font-size="11" text-anchor="end" fill="#64748b">{escape(fmt.format(v))}{unit}</text>')
    if lo < 0:
        out.append(f'<line x1="{left}" x2="{width - right}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="#94a3b8"/>')
    bw = max(8, (group - 14) / max(len(bars), 1))
    for gi, lab in enumerate(labels):
        gx = left + gi * group + 7
        for bi, (name, vals, col) in enumerate(bars):
            v = vals[gi] if gi < len(vals) else None
            if v is None:
                continue
            x = gx + bi * bw
            y0, y1 = y(max(v, 0)), y(min(v, 0))
            out.append(f'<rect x="{x:.1f}" y="{y0:.1f}" width="{bw - 2:.1f}" height="{max(y1 - y0, 1):.1f}" rx="3" fill="{col}"><title>{escape(name)}: {escape(fmt.format(v))}{unit}</title></rect>')
            out.append(f'<text x="{x + (bw - 2) / 2:.1f}" y="{(y0 - 4) if v >= 0 else (y1 + 12):.1f}" font-size="10" text-anchor="middle" fill="#334155">{escape(fmt.format(v))}</text>')
        lx = gx + (bw * len(bars)) / 2
        out.append(f'<text transform="translate({lx:.1f},{height - bottom + 14}) rotate(-35)" font-size="11" text-anchor="end" fill="#334155">{escape(str(lab))[:22]}</text>')
    if line:
        name, vals, col = line
        pts = [(left + i * group + 7 + (bw * len(bars)) / 2, y(v)) for i, v in enumerate(vals) if v is not None]
        if len(pts) > 1:
            out.append(f'<polyline fill="none" stroke="{col}" stroke-width="2.5" points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in pts)}"/>')
        for (a, b), v in zip(pts, [v for v in vals if v is not None]):
            out.append(f'<circle cx="{a:.1f}" cy="{b:.1f}" r="3.5" fill="{col}"><title>{escape(name)}: {escape(fmt.format(v))}{unit}</title></circle>')
    out.append('</svg>')
    legend = ''.join(f'<span class="me-3"><span style="display:inline-block;width:12px;height:12px;border-radius:3px;background:{c};vertical-align:-1px"></span> {escape(n)}</span>' for n, _, c in bars)
    if line:
        legend += f'<span><span style="display:inline-block;width:14px;height:3px;background:{line[2]};vertical-align:3px"></span> {escape(line[0])}</span>'
    return mark_safe(f'<div class="es-card es-card-body mb-3"><div class="small mb-2">{legend}</div><div style="overflow-x:auto">{"".join(out)}</div></div>')
