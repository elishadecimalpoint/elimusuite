"""Chart and calendar shapes for the dashboards, drawn as inline SVG so no chart library is needed."""
import calendar
from datetime import date, timedelta

COLORS = ['#5b5ff6', '#ffb020', '#14b8a6', '#f0527a', '#a855f7', '#0ea5e9']


def area_chart(labels, series, width=600, height=220):
    """series: [(name, [values])]. Smooth curves that never dip below the real values."""
    top = max([float(v) for _, values in series for v in values] + [1])
    left, right, head, foot = 8, 8, 10, 24
    step = (width - left - right) / max(len(labels) - 1, 1)
    base = height - foot
    out = []
    for i, (name, values) in enumerate(series):
        pts = [(left + n * step, base - float(v) / top * (base - head)) for n, v in enumerate(values)]
        line = f'M{pts[0][0]:.1f},{pts[0][1]:.1f}'
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            mid = (x0 + x1) / 2
            line += f' C{mid:.1f},{y0:.1f} {mid:.1f},{y1:.1f} {x1:.1f},{y1:.1f}'
        out.append({'name': name, 'color': COLORS[i], 'line': line, 'area': f'{line} L{pts[-1][0]:.1f},{base} L{pts[0][0]:.1f},{base} Z',
                    'points': [{'x': round(x, 1), 'y': round(y, 1), 'title': f'{name}, {labels[n]}: {values[n]:,}'} for n, (x, y) in enumerate(pts)]})
    every = max(len(labels) // 7, 1)
    ticks = [{'x': round(left + n * step, 1), 'text': t, 'anchor': 'start' if n == 0 else 'end' if n == len(labels) - 1 else 'middle'}
             for n, t in enumerate(labels) if (len(labels) - 1 - n) % every == 0]
    return {'series': out, 'ticks': ticks, 'width': width, 'height': height, 'label_y': height - 6}


def donut(parts):
    """parts: [(label, value)] -> segments on a circle whose circumference is 100."""
    total = float(sum(v for _, v in parts)) or 0
    rows, used = [], 0.0
    for i, (label, value) in enumerate(parts):
        share = float(value) / total * 100 if total else 0
        rows.append({'label': label, 'value': value, 'color': COLORS[i % len(COLORS)], 'share': round(share, 2),
                     'rest': round(100 - share, 2), 'offset': round(25 - used, 2), 'percent': round(share)})
        used += share
    return {'rows': rows, 'total': total}


def month_grid(today, busy_days=()):
    return {'title': today.strftime('%B %Y'), 'weeks': [[{'n': d.day, 'in': d.month == today.month, 'today': d == today, 'busy': d in busy_days}
                                                        for d in week] for week in calendar.Calendar().monthdatescalendar(today.year, today.month)]}


def month_starts(today, count=6):
    out, y, m = [], today.year, today.month
    for _ in range(count):
        out.append(date(y, m, 1))
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return out[::-1]


def days_back(today, count=14):
    return [today - timedelta(days=n) for n in range(count - 1, -1, -1)]
