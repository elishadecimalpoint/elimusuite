"""Tiny dependency-free SVG charts (work offline, print cleanly, no JavaScript)."""
from html import escape

PALETTE = ['#2a6fdb', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#0ea5e9', '#d946ef', '#84cc16', '#f97316', '#14b8a6', '#64748b', '#e11d48',
           '#22c55e', '#a855f7', '#0891b2']


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def line_chart(labels, series, *, y_max=None, y_min=0, height=260, width=760, y_label='', show_values=False):
    """series: list of (name, [values aligned with labels]) — None values break the line."""
    pad_l, pad_r, pad_t, pad_b = 44, 16, 14, 46
    vals = [_f(v) for _, vs in series for v in vs if _f(v) is not None]
    if not labels or not vals:
        return '<div class="an-empty">Not enough data for a chart yet.</div>'
    top = y_max if y_max is not None else max(vals) * 1.1 or 1
    top = float(top)
    bottom = float(y_min)
    plot_w, plot_h = width - pad_l - pad_r, height - pad_t - pad_b
    n = len(labels)
    inset = 46
    x = lambda i: pad_l + inset + ((plot_w - 2 * inset) * (i / (n - 1) if n > 1 else 0.5))
    y = lambda v: pad_t + plot_h - (plot_h * (v - bottom) / ((top - bottom) or 1))
    out = [f'<svg viewBox="0 0 {width} {height}" class="an-chart" role="img" aria-label="{escape(y_label or "Trend chart")}" preserveAspectRatio="xMidYMid meet">']
    steps = 4
    for i in range(steps + 1):
        v = bottom + (top - bottom) * i / steps
        yy = y(v)
        out.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{yy:.1f}" y2="{yy:.1f}" class="an-grid"/><text x="{pad_l - 6}" y="{yy + 4:.1f}" text-anchor="end" class="an-axis">{v:.1f}</text>')
    for i, lab in enumerate(labels):
        lab = escape(str(lab))
        short = lab if len(lab) <= 18 else lab[:17] + '…'
        out.append(f'<text x="{x(i):.1f}" y="{height - pad_b + 16}" text-anchor="middle" class="an-axis"><title>{lab}</title>{short}</text>')
    for si, (name, vs) in enumerate(series):
        color = PALETTE[si % len(PALETTE)]
        seg, segs = [], []
        for i, v in enumerate(vs):
            fv = _f(v)
            if fv is None:
                if seg:
                    segs.append(seg)
                seg = []
            else:
                seg.append((x(i), y(fv), fv))
        if seg:
            segs.append(seg)
        for sg in segs:
            if len(sg) > 1:
                pts = ' '.join(f'{a:.1f},{b:.1f}' for a, b, _ in sg)
                out.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>')
            for a, b, fv in sg:
                out.append(f'<circle cx="{a:.1f}" cy="{b:.1f}" r="3.6" fill="{color}"><title>{escape(name)}: {fv:.2f}</title></circle>')
                if show_values:
                    out.append(f'<text x="{a:.1f}" y="{b - 8:.1f}" text-anchor="middle" class="an-val">{fv:.2f}</text>')
    out.append('</svg>')
    legend = ''.join(f'<span><i style="background:{PALETTE[i % len(PALETTE)]}"></i>{escape(name)}</span>' for i, (name, _) in enumerate(series)) if len(series) > 1 else ''
    return ''.join(out) + (f'<div class="an-legend">{legend}</div>' if legend else '')


def bar_chart(items, *, height=230, width=760, y_max=None, color='#2a6fdb', value_fmt='{:.2f}', highlight=None):
    """items: list of (label, value)."""
    pad_l, pad_r, pad_t, pad_b = 40, 10, 18, 52
    vals = [_f(v) or 0 for _, v in items]
    if not items:
        return '<div class="an-empty">No data.</div>'
    top = float(y_max if y_max is not None else (max(vals) * 1.15 or 1))
    plot_w, plot_h = width - pad_l - pad_r, height - pad_t - pad_b
    bw = plot_w / len(items)
    out = [f'<svg viewBox="0 0 {width} {height}" class="an-chart" role="img" aria-label="Bar chart">']
    for i in range(5):
        v = top * i / 4
        yy = pad_t + plot_h - plot_h * v / top
        out.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{yy:.1f}" y2="{yy:.1f}" class="an-grid"/><text x="{pad_l - 5}" y="{yy + 4:.1f}" text-anchor="end" class="an-axis">{v:.0f}</text>')
    for i, (label, v) in enumerate(items):
        fv = _f(v) or 0
        h = plot_h * fv / top if top else 0
        x0 = pad_l + i * bw + bw * 0.15
        c = highlight.get(label, color) if isinstance(highlight, dict) else color
        lab = escape(str(label))
        short = lab if len(lab) <= 10 else lab[:9] + '…'
        out.append(f'<rect x="{x0:.1f}" y="{pad_t + plot_h - h:.1f}" width="{bw * 0.7:.1f}" height="{h:.1f}" rx="3" fill="{c}"><title>{lab}: {value_fmt.format(fv)}</title></rect>')
        out.append(f'<text x="{x0 + bw * 0.35:.1f}" y="{pad_t + plot_h - h - 4:.1f}" text-anchor="middle" class="an-val">{value_fmt.format(fv)}</text>')
        out.append(f'<text x="{x0 + bw * 0.35:.1f}" y="{height - pad_b + 15}" text-anchor="middle" class="an-axis"><title>{lab}</title>{short}</text>')
    out.append('</svg>')
    return ''.join(out)


def grade_colors(grades):
    """Green for top grades through red for the lowest."""
    n = len(grades)
    cols = ['#15803d', '#16a34a', '#22c55e', '#4ade80', '#84cc16', '#a3e635', '#facc15', '#fbbf24', '#f59e0b', '#f97316', '#ef4444', '#dc2626']
    if n <= 1:
        return {g: cols[0] for g in grades}
    return {g: cols[round(i * (len(cols) - 1) / (n - 1))] for i, g in enumerate(grades)}
