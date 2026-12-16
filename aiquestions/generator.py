"""Retrieve curriculum/notes excerpts and generate questions grounded only in them."""
import json
import math
import random
import re
from collections import Counter

from django.db.models import Q

from resources.models import ResourceFile, LEVEL_LABEL
from .extract import index_file
from .models import SourceChunk

STOP = set('''a an the and or of to in on for by with from at as is are was were be been this that these those it its into than then there their
which who whom what when where why how should would could can may will shall not no yes all any each other such some more most very also
learner learners able use using used including include e g i e etc per one two three'''.split())
KINDS = ['SINGLE', 'MULTI', 'TRUE_FALSE', 'SHORT', 'NUMBER', 'ESSAY']


def level_code(class_level):
    name = (getattr(class_level, 'name', '') or '').strip().upper()
    m = re.match(r'(GRADE|FORM)\s*(\d+)', name)
    if m:
        return ('G' if m.group(1) == 'GRADE' else 'F') + m.group(2)
    return {'PP1': 'PP1', 'PP 1': 'PP1', 'PP2': 'PP2', 'PP 2': 'PP2', 'PLAYGROUP 1': 'PLAYGROUP', 'PLAYGROUP 2': 'PLAYGROUP', 'BABY CLASS': 'PLAYGROUP'}.get(name, '')


def words(text):
    return [w for w in re.findall(r"[a-z][a-z'-]{2,}", (text or '').lower()) if w not in STOP]


def candidate_files(request, class_level, subject):
    """Library files this user may read, for this level (or all levels) and subject (or general)."""
    from resources.access import visible_collections
    code = level_code(class_level)
    cols = visible_collections(request).filter(rtype__in=['CURRICULUM', 'NOTES', 'BOOKLET', 'TOPICAL', 'GUIDE', 'POWERPOINT', 'SCHEME', 'OTHER'])
    if code:
        cols = cols.filter(level__in=[code, 'ALL'])
    files = ResourceFile.objects.filter(collection__in=cols).exclude(file='').select_related('collection')
    if subject:
        name = subject.name.split()[0]
        files = files.filter(Q(subject__icontains=name) | Q(collection__subject__icontains=name) | Q(title__icontains=name) |
                             (Q(subject='') & Q(collection__subject='')))
    order = {'CURRICULUM': 0, 'NOTES': 1}
    return sorted(files, key=lambda f: (order.get(f.collection.rtype, 2), f.title))


def retrieve(files, query, k=8, max_chars=7500):
    for f in files:
        index_file(f)
    chunks = list(SourceChunk.objects.filter(rfile__in=files).select_related('rfile__collection'))
    if not chunks:
        return []
    q = Counter(words(query))
    df = Counter()
    toks = []
    for c in chunks:
        t = Counter(words(c.heading + ' ' + c.text))
        toks.append(t)
        df.update(set(t))
    n = len(chunks)
    scored = []
    for c, t in zip(chunks, toks):
        length = sum(t.values()) or 1
        s = 0.0
        for w in q:
            if t[w]:
                idf = math.log(1 + n / (1 + df[w]))
                s += idf * (t[w] * 2.2) / (t[w] + 1.2 * (0.25 + 0.75 * length / 180))
        if c.rfile.collection.rtype == 'CURRICULUM':
            s *= 1.25
        if q and any(w in (c.heading or '').lower() for w in q):
            s *= 1.3
        scored.append((s, c))
    scored.sort(key=lambda x: -x[0])
    out, total = [], 0
    for s, c in scored:
        if s <= 0 or len(out) >= k or total + len(c.text) > max_chars:
            continue
        out.append({'n': len(out) + 1, 'file_id': c.rfile_id, 'title': c.rfile.title, 'type': c.rfile.collection.get_rtype_display(),
                    'page': c.page, 'heading': c.heading, 'text': c.text})
        total += len(c.text)
    return out


SYSTEM = (
    'You set assessment questions for Kenyan CBC learners STRICTLY from the curriculum design and notes excerpts provided. '
    'Rules: (1) Use only facts, outcomes and content found in the numbered excerpts — never outside knowledge. '
    '(2) Every question must list the excerpt numbers it is based on in "source", and quote the specific learning outcome or '
    'content it assesses in "basis" (max 25 words, copied from the excerpt). (3) Match the grade level and the suggested learning '
    'experiences / assessment rubrics in the design. (4) If the excerpts do not cover the requested topic, return no questions and '
    'explain in "gap". Reply with JSON only: {"questions":[{"type":"SINGLE|MULTI|TRUE_FALSE|SHORT|NUMBER|ESSAY","text":"...",'
    '"options":["..."],"correct":[...],"marks":1,"explanation":"marking guide / expected answer","source":[1],"basis":"..."}],"gap":""}. '
    'SINGLE/TRUE_FALSE: correct = [zero-based option index]; MULTI: several indices; SHORT: accepted answers; NUMBER: [value, tolerance]; '
    'ESSAY: [] with the marking points in "explanation".'
)


def ai_generate(excerpts, *, subject, class_name, topic, count, kinds, difficulty):
    from academics.ai import complete, AIError
    ctx = '\n\n'.join(f"[{e['n']}] {e['type']}: {e['title']}{', page ' + str(e['page']) if e['page'] else ''}"
                      f"{' — ' + e['heading'] if e['heading'] else ''}\n{e['text']}" for e in excerpts)
    prompt = (f'EXCERPTS\n{ctx}\n\nTASK\nLearning area: {subject}\nGrade/class: {class_name}\nStrand / sub-strand / topic: {topic}\n'
              f'Number of questions: {count}\nQuestion types: {", ".join(kinds)}\nDifficulty: {difficulty}\nReturn the JSON now.')
    text = complete(prompt, system=SYSTEM, max_tokens=4000)
    m = re.search(r'\{.*\}', text, re.S)
    if not m:
        raise AIError('The AI reply did not contain JSON. Try again.')
    data = json.loads(m.group(0))
    return validate(data.get('questions') or [], excerpts, kinds), (data.get('gap') or '').strip()


def validate(questions, excerpts, kinds):
    """Keep only well-formed questions that cite at least one real excerpt."""
    valid_n = {e['n'] for e in excerpts}
    out = []
    for q in questions:
        try:
            kind = str(q.get('type') or '').upper()
            src = [int(x) for x in (q.get('source') or []) if int(x) in valid_n]
            text = str(q.get('text') or '').strip()
            if kind not in KINDS or not text or not src:
                continue
            opts = [str(o) for o in (q.get('options') or [])]
            correct = q.get('correct') or []
            if kind == 'TRUE_FALSE':
                opts = ['True', 'False']
            if kind in ('SINGLE', 'MULTI', 'TRUE_FALSE'):
                correct = [int(i) for i in correct]
                if len(opts) < 2 or not correct or any(i < 0 or i >= len(opts) for i in correct) or (kind != 'MULTI' and len(correct) != 1):
                    continue
            out.append({'type': kind, 'text': text, 'options': opts if kind in ('SINGLE', 'MULTI', 'TRUE_FALSE') else [],
                        'correct': correct, 'marks': float(q.get('marks') or (4 if kind == 'ESSAY' else 1)),
                        'explanation': str(q.get('explanation') or '').strip(), 'source': src, 'basis': str(q.get('basis') or '')[:300]})
        except (TypeError, ValueError):
            continue
    return out


# ------------------------------------------------------------------ offline generator (no AI key)
DEF = re.compile(r"^(?P<term>[A-Z][A-Za-z'()\- ]{2,40}?)\s+(?:is|are|refers to|means|is defined as|is called)\s+(?P<rest>.{20,220}?)[.;]$")
OUTCOME = re.compile(r'(?:^|\n)\s*(?:[a-h]\)|\([a-h]\)|[•\-–])\s*(?P<o>[a-z][^\n]{12,180})')
VERB_Q = {'identify': 'Identify', 'describe': 'Describe', 'explain': 'Explain', 'discuss': 'Discuss', 'state': 'State', 'name': 'Name',
          'outline': 'Outline', 'list': 'List', 'distinguish': 'Distinguish', 'compare': 'Compare', 'demonstrate': 'Describe how to demonstrate',
          'use': 'Explain how to use', 'appreciate': 'Explain the importance of', 'classify': 'Classify', 'analyse': 'Analyse', 'analyze': 'Analyse'}


def _sentences(text):
    text = re.sub(r'\s+', ' ', text)
    return [s.strip() for s in re.split(r'(?<=[.;])\s+(?=[A-Z])', text) if 30 <= len(s.strip()) <= 260]


def offline_generate(excerpts, *, count, kinds, seed=None):
    rnd = random.Random(seed)
    defs, outcomes = [], []
    for e in excerpts:
        for s in _sentences(e['text']):
            m = DEF.match(s)
            if m and len(m.group('term').split()) <= 5:
                defs.append((m.group('term').strip(), m.group('rest').strip(), s, e['n']))
        for m in OUTCOME.finditer(e['text']):
            o = m.group('o').strip().rstrip('.;,')
            first = o.split()[0].lower()
            if first in VERB_Q:
                outcomes.append((o, e['n']))
    terms = list(dict.fromkeys(d[0] for d in defs))
    out = []
    pool = []
    for term, rest, sentence, n in defs:
        if 'SINGLE' in kinds and len(terms) >= 3:
            wrong = rnd.sample([t for t in terms if t != term], min(3, len(terms) - 1))
            opts = wrong + [term]
            rnd.shuffle(opts)
            pool.append({'type': 'SINGLE', 'text': f'Which term is described as follows: "{rest[0].upper() + rest[1:]}"?', 'options': opts,
                         'correct': [opts.index(term)], 'marks': 1, 'explanation': sentence, 'source': [n], 'basis': sentence[:200]})
        if 'SHORT' in kinds:
            pool.append({'type': 'SHORT', 'text': f'Fill in the blank: ________ {sentence[len(term):].strip()}', 'options': [], 'correct': [term],
                         'marks': 1, 'explanation': sentence, 'source': [n], 'basis': sentence[:200]})
        if 'TRUE_FALSE' in kinds:
            swap = next((t for t in terms if t != term), None)
            if swap and rnd.random() < 0.5:
                pool.append({'type': 'TRUE_FALSE', 'text': f'True or false: {swap} {sentence[len(term):].strip()}', 'options': ['True', 'False'],
                             'correct': [1], 'marks': 1, 'explanation': f'False. {sentence}', 'source': [n], 'basis': sentence[:200]})
            else:
                pool.append({'type': 'TRUE_FALSE', 'text': f'True or false: {sentence}', 'options': ['True', 'False'], 'correct': [0],
                             'marks': 1, 'explanation': 'True, as stated in the notes.', 'source': [n], 'basis': sentence[:200]})
    for o, n in outcomes:
        if 'ESSAY' in kinds or 'SHORT' in kinds:
            verb = o.split()[0].lower()
            q = f'{VERB_Q[verb]} {o[len(verb):].strip()}.'
            pool.append({'type': 'ESSAY', 'text': q[0].upper() + q[1:], 'options': [], 'correct': [], 'marks': 4,
                         'explanation': f'Award marks for points that show the learner can {o}.', 'source': [n], 'basis': o[:200]})
    rnd.shuffle(pool)
    seen = set()
    for q in pool:
        key = q['text'][:60]
        if key in seen:
            continue
        seen.add(key)
        out.append(q)
        if len(out) >= count:
            break
    return out
