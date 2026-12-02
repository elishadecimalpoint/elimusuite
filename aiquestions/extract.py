"""Read text from resource files (PDF, Word, text) and split it into searchable chunks."""
import os
import re

from .models import SourceText, SourceChunk

CHUNK = 1100


def _pdf(path):
    from pypdf import PdfReader
    reader = PdfReader(path)
    return [(i + 1, page.extract_text() or '') for i, page in enumerate(reader.pages)]


def _docx(path):
    import docx
    doc = docx.Document(path)
    lines = []
    for p in doc.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        if (p.style and p.style.name or '').lower().startswith('heading'):
            t = f'## {t}'
        lines.append(t)
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                lines.append(' | '.join(dict.fromkeys(cells)))
    return [(1, '\n'.join(lines))]


def _pptx(path):
    try:
        from pptx import Presentation
    except ImportError:
        return []
    out = []
    for i, slide in enumerate(Presentation(path).slides, 1):
        out.append((i, '\n'.join(sh.text_frame.text for sh in slide.shapes if getattr(sh, 'has_text_frame', False))))
    return out


def read_pages(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == '.pdf':
        return _pdf(path)
    if ext == '.docx':
        return _docx(path)
    if ext == '.pptx':
        return _pptx(path)
    if ext in ('.txt', '.md', '.csv'):
        with open(path, encoding='utf-8', errors='replace') as fh:
            return [(1, fh.read())]
    return []


def _clean(text):
    text = text.replace('­', '').replace('\r', '')
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _chunks(pages):
    """Split into ~1,100-character chunks; a new heading (strand / sub-strand) always starts a new chunk."""
    n = 0
    heading = ''
    for page, text in pages:
        buf, buf_heading = '', heading
        for para in re.split(r'\n\s*\n|\n(?=[A-Z0-9][^\n]{0,80}\n)', _clean(text)):
            para = para.strip()
            if not para:
                continue
            first = para.split('\n', 1)[0]
            is_heading = first.startswith('## ') or (len(first) < 80 and (first.isupper() or bool(re.match(r'^(Strand|Sub[- ]?strand|\d+(\.\d+)+)\b', first, re.I))))
            if (is_heading and buf.strip() and len(buf) > 200) or (len(buf) + len(para) > CHUNK and buf):
                n += 1
                yield n, page, buf_heading, buf.strip()
                buf = ''
            if is_heading:
                heading = first.lstrip('# ').strip()[:200]
            if not buf:
                buf_heading = heading
            buf += para + '\n\n'
        if buf.strip():
            n += 1
            yield n, page, buf_heading, buf.strip()


def index_file(rfile, force=False):
    """Extract and store text for a ResourceFile. Returns the SourceText row."""
    st = SourceText.objects.filter(rfile=rfile).first()
    size = rfile.size or (rfile.file.size if rfile.file else 0)
    if st and not force and st.file_size == size and st.status != 'ERROR':
        return st
    st = st or SourceText(rfile=rfile)
    SourceChunk.objects.filter(rfile=rfile).delete()
    if not rfile.file:
        st.status, st.error, st.chars = 'EMPTY', 'External links cannot be read; upload the file instead.', 0
        st.save()
        return st
    try:
        pages = read_pages(rfile.file.path)
    except Exception as exc:
        st.status, st.error = 'ERROR', f'{type(exc).__name__}: {exc}'[:255]
        st.save()
        return st
    rows = [SourceChunk(rfile=rfile, n=n, page=p, heading=h, text=t) for n, p, h, t in _chunks(pages)]
    SourceChunk.objects.bulk_create(rows)
    st.chars = sum(len(r.text) for r in rows)
    st.pages = len(pages)
    st.file_size = size
    st.status = 'OK' if st.chars > 40 else 'EMPTY'
    st.error = '' if st.status == 'OK' else 'No readable text (a scanned PDF needs OCR first).'
    st.save()
    return st
