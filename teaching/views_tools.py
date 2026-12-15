"""Learning tools (built-in interactive practice tools) and AI tutor chats."""
import re

from django.contrib import messages
from django.db.models import Q
from django.http import Http404, HttpResponseForbidden
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import mark_safe

from academics.ai import ai_configured, complete, AIError
from academics.models import Strand, SubStrand, LearningOutcome
from school.access_control import permission_required, request_has_permission
from school.models import Student, Guardian, Subject
from school.simple_page import page, badge, link, button, post_button
from .models import ToolSetting, TutorChat, TutorMessage

TOOL_NAV = [('learning_tools', 'Learning tools'), ('tutor_chats', 'AI tutor chats')]
PORTAL_NAV = [('portal_lessons', 'My lessons'), ('portal_tools', 'Learning tools'), ('portal_tutor', 'AI tutor')]

TOOLS = {
    'times-tables': ('Times-tables trainer', '✖️', 'Practise multiplication facts with a timer and instant feedback.'),
    'fractions': ('Fraction visualiser', '🍰', 'Drag the sliders to see fractions as bars and decimals, and compare them.'),
    'converter': ('Unit converter', '📏', 'Convert length, mass, volume and time, the way Grade 4–9 measurement lessons need.'),
    'timer': ('Class timer and stopwatch', '⏱️', 'A countdown timer and stopwatch for practical lessons and group work.'),
}

TOOL_HTML = {
    'times-tables': '''
<div class="es-card"><div class="es-card-body">
<div class="row g-2 mb-3"><div class="col-6 col-md-3"><label class="small fw-semibold">Table</label><select id="tt-n" class="form-select"><option value="0">Mixed 2–12</option>''' + ''.join(f'<option>{n}</option>' for n in range(2, 13)) + '''</select></div>
<div class="col-6 col-md-3 d-flex align-items-end"><button id="tt-start" class="btn btn-primary w-100">Start (10 questions)</button></div></div>
<div id="tt-box" class="d-none"><div class="display-6 mb-2" id="tt-q"></div><div class="d-flex gap-2 mb-2" style="max-width:320px"><input id="tt-a" type="number" class="form-control form-control-lg" inputmode="numeric"><button id="tt-go" class="btn btn-success">Check</button></div>
<div id="tt-fb" class="mb-2"></div><div class="small text-muted">Question <span id="tt-i">0</span>/10 · Score <span id="tt-s">0</span> · Time <span id="tt-t">0</span>s</div></div></div></div>
<script>(function(){var n=0,i=0,s=0,a,b,t0,timer;var q=document.getElementById('tt-q'),box=document.getElementById('tt-box'),inp=document.getElementById('tt-a'),fb=document.getElementById('tt-fb');
function next(){i++;if(i>10){clearInterval(timer);q.textContent='Finished! You scored '+s+' / 10';fb.textContent='';inp.disabled=true;return}
var f=+document.getElementById('tt-n').value;a=f||2+Math.floor(Math.random()*11);b=1+Math.floor(Math.random()*12);q.textContent=a+' × '+b+' = ?';document.getElementById('tt-i').textContent=i;inp.value='';inp.focus()}
document.getElementById('tt-start').onclick=function(){i=0;s=0;inp.disabled=false;box.classList.remove('d-none');t0=Date.now();clearInterval(timer);timer=setInterval(function(){document.getElementById('tt-t').textContent=Math.round((Date.now()-t0)/1000)},500);document.getElementById('tt-s').textContent=0;fb.textContent='';next()};
function check(){if(inp.value==='')return;if(+inp.value===a*b){s++;fb.innerHTML='<span class="text-success fw-semibold">Correct!</span>'}else{fb.innerHTML='<span class="text-danger fw-semibold">Not quite: '+a+' × '+b+' = '+(a*b)+'</span>'}document.getElementById('tt-s').textContent=s;next()}
document.getElementById('tt-go').onclick=check;inp.addEventListener('keydown',function(e){if(e.key==='Enter')check()})})();</script>''',
    'fractions': '''
<div class="es-card"><div class="es-card-body">
<div class="row g-3"><div class="col-md-6" id="fr-a"></div><div class="col-md-6" id="fr-b"></div></div><div id="fr-cmp" class="fw-semibold mt-3"></div></div></div>
<script>(function(){function mk(id,n0,d0){var el=document.getElementById(id);el.innerHTML='<div class="d-flex gap-2 align-items-center mb-1"><input type="number" min="0" max="24" value="'+n0+'" class="form-control form-control-sm n" style="width:80px"> <span>/</span> <input type="number" min="1" max="24" value="'+d0+'" class="form-control form-control-sm d" style="width:80px"><span class="dec ms-2 text-muted"></span></div><div class="bar" style="display:flex;height:42px;border:2px solid #334155;border-radius:6px;overflow:hidden"></div>';return el}
var A=mk('fr-a',1,2),B=mk('fr-b',3,4);function val(e){var n=Math.max(0,Math.min(24,+e.querySelector('.n').value||0)),d=Math.max(1,Math.min(24,+e.querySelector('.d').value||1));return[n,d]}
function draw(e){var v=val(e),bar=e.querySelector('.bar');bar.innerHTML='';for(var i=0;i<v[1];i++){var c=document.createElement('div');c.style.flex='1';c.style.borderRight=i<v[1]-1?'1px solid #334155':'none';c.style.background=i<v[0]?'#10b981':'#fff';bar.appendChild(c)}e.querySelector('.dec').textContent='= '+(v[0]/v[1]).toFixed(3)+(v[0]>v[1]?' (improper)':'')}
function upd(){draw(A);draw(B);var x=val(A),y=val(B),l=x[0]*y[1],r=y[0]*x[1];document.getElementById('fr-cmp').textContent=l===r?'The two fractions are equal.':(l>r?'The first fraction is bigger.':'The second fraction is bigger.')}
document.querySelectorAll('#fr-a input,#fr-b input').forEach(function(i){i.addEventListener('input',upd)});upd()})();</script>''',
    'converter': '''
<div class="es-card"><div class="es-card-body"><div class="row g-2 align-items-end"><div class="col-md-3"><label class="small fw-semibold">Type</label><select id="cv-k" class="form-select"></select></div>
<div class="col-md-3"><label class="small fw-semibold">Value</label><input id="cv-v" type="number" step="any" value="1" class="form-control"></div>
<div class="col-md-3"><label class="small fw-semibold">From</label><select id="cv-f" class="form-select"></select></div><div class="col-md-3"><label class="small fw-semibold">To</label><select id="cv-t" class="form-select"></select></div></div>
<div class="display-6 mt-3" id="cv-out"></div></div></div>
<script>(function(){var U={Length:{mm:.001,cm:.01,m:1,km:1000},Mass:{g:.001,kg:1,tonne:1000},Volume:{ml:.001,l:1,'m³':1000},Time:{seconds:1,minutes:60,hours:3600,days:86400}};
var k=document.getElementById('cv-k'),f=document.getElementById('cv-f'),t=document.getElementById('cv-t'),v=document.getElementById('cv-v');Object.keys(U).forEach(function(x){k.add(new Option(x))});
function fill(){f.innerHTML='';t.innerHTML='';Object.keys(U[k.value]).forEach(function(u,i){f.add(new Option(u));t.add(new Option(u))});t.selectedIndex=1;calc()}
function calc(){var u=U[k.value],r=(+v.value||0)*u[f.value]/u[t.value];document.getElementById('cv-out').textContent=(+r.toPrecision(10))+' '+t.value}
k.onchange=fill;[f,t,v].forEach(function(e){e.addEventListener('input',calc)});fill()})();</script>''',
    'timer': '''
<div class="row g-3"><div class="col-md-6"><div class="es-card"><div class="es-card-head"><h2>Countdown</h2></div><div class="es-card-body text-center">
<div class="display-3" id="tm-c">05:00</div><div class="d-flex gap-2 justify-content-center my-2"><input id="tm-m" type="number" min="1" max="180" value="5" class="form-control" style="width:90px"> <span class="align-self-center">minutes</span></div>
<button id="tm-cs" class="btn btn-primary">Start</button> <button id="tm-cr" class="btn btn-soft">Reset</button></div></div></div>
<div class="col-md-6"><div class="es-card"><div class="es-card-head"><h2>Stopwatch</h2></div><div class="es-card-body text-center"><div class="display-3" id="tm-s">00:00.0</div>
<button id="tm-ss" class="btn btn-primary">Start</button> <button id="tm-sr" class="btn btn-soft">Reset</button></div></div></div></div>
<script>(function(){function f(ms,d){var s=Math.max(0,ms)/1000,m=Math.floor(s/60),x=s-m*60;return(m<10?'0':'')+m+':'+(x<10?'0':'')+x.toFixed(d)}
var cT,cEnd,cRun=false,cEl=document.getElementById('tm-c');function cReset(){clearInterval(cT);cRun=false;document.getElementById('tm-cs').textContent='Start';cEl.textContent=f((+document.getElementById('tm-m').value||1)*60000,0).replace(/\\..*/,'')}
document.getElementById('tm-cs').onclick=function(){if(cRun){clearInterval(cT);cRun=false;this.textContent='Resume';return}var left=cEl.textContent.split(':');var ms=(+left[0]*60+ +left[1])*1000;if(this.textContent==='Start')ms=(+document.getElementById('tm-m').value||1)*60000;cEnd=Date.now()+ms;cRun=true;this.textContent='Pause';cT=setInterval(function(){var r=cEnd-Date.now();cEl.textContent=f(Math.ceil(r/1000)*1000,0).replace(/\\..*/,'');if(r<=0){clearInterval(cT);cRun=false;cEl.textContent='00:00';cEl.style.color='#dc2626';document.getElementById('tm-cs').textContent='Start'}},200)};
document.getElementById('tm-cr').onclick=function(){cEl.style.color='';cReset()};cReset();
var sT,sStart,sAcc=0,sRun=false,sEl=document.getElementById('tm-s');document.getElementById('tm-ss').onclick=function(){if(sRun){clearInterval(sT);sAcc+=Date.now()-sStart;sRun=false;this.textContent='Resume';return}sStart=Date.now();sRun=true;this.textContent='Stop';sT=setInterval(function(){sEl.textContent=f(sAcc+Date.now()-sStart,1)},100)};
document.getElementById('tm-sr').onclick=function(){clearInterval(sT);sRun=false;sAcc=0;sEl.textContent='00:00.0';document.getElementById('tm-ss').textContent='Start'}})();</script>''',
}


def _enabled(key):
    s = ToolSetting.objects.filter(key=key).first()
    return s.enabled if s else True


def _tool_cards(request, tools):
    cards = ''.join(f'<div class="col-md-6 col-xl-3"><a class="es-card h-100 d-block text-decoration-none" href="{reverse("learning_tool", args=[k])}"><div class="es-card-body"><div style="font-size:34px">{v[1]}</div>'
                    f'<div class="fw-semibold">{escape(v[0])}</div><div class="small text-muted">{escape(v[2])}</div></div></a></div>' for k, v in tools)
    return mark_safe(f'<div class="row g-3">{cards}</div>')


@permission_required('learning.view')
def learning_tools(request):
    can = request_has_permission(request, 'learning.manage')
    if request.method == 'POST' and can:
        for key in list(TOOLS) + ['ai-tutor']:
            ToolSetting.objects.update_or_create(key=key, defaults={'enabled': request.POST.get(f'tool_{key}') == '1', 'school': request.current_school})
        messages.success(request, 'Learner access updated.')
        return redirect('learning_tools')
    side = ''
    if can:
        boxes = ''.join(f'<label class="d-block"><input type="checkbox" name="tool_{k}" value="1" {"checked" if _enabled(k) else ""}> {escape(v[0])}</label>' for k, v in TOOLS.items())
        boxes += f'<label class="d-block"><input type="checkbox" name="tool_ai-tutor" value="1" {"checked" if _enabled("ai-tutor") else ""}> AI tutor for learners</label>'
        side = mark_safe(f'<form method="post" class="es-card mb-3"><input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}"><div class="es-card-head"><h2>Available to learners</h2></div>'
                         f'<div class="es-card-body d-grid gap-1">{boxes}<div><button class="btn btn-primary btn-sm mt-2">Save</button></div></div></form>')
    return page(request, kicker='Teaching', title='Learning tools', intro='Interactive practice tools that work without internet once the page is open. Tick which tools learners can use.', nav=TOOL_NAV, active='learning_tools',
                extra_html=_tool_cards(request, TOOLS.items()), side_html=side)


@permission_required('portal.view')
def portal_tools(request):
    return page(request, kicker='Learning', title='Learning tools', nav=PORTAL_NAV, active='portal_tools', extra_html=_tool_cards(request, [(k, v) for k, v in TOOLS.items() if _enabled(k)]))


@permission_required('portal.view')
def learning_tool(request, key):
    if key not in TOOLS or (not _enabled(key) and not request.user.is_staff):
        raise Http404('Tool not available.')
    title, emoji, desc = TOOLS[key]
    return page(request, kicker='Learning tools', title=f'{emoji} {title}', intro=desc, nav=TOOL_NAV if request.user.is_staff else PORTAL_NAV, active='learning_tools' if request.user.is_staff else 'portal_tools',
                extra_html=mark_safe(TOOL_HTML[key]))


# ================================================================== AI tutor
DISTRESS = re.compile(r'\b(kill myself|suicide|want to die|end my life|hurt myself|self[- ]harm|cut myself|being abused|abuses me|touches me|rape[d]?|hit me|beats me|no one cares|hate my life)\b', re.I)
SUPPORT_REPLY = ("I'm really sorry you're going through this, and I'm glad you told someone. You matter. Please talk to a trusted adult today: your class teacher, "
                 "a parent or guardian, or the school counsellor. If you are in danger right now, tell an adult near you straight away. "
                 "In Kenya you can also call the free Childline helpline on 116 at any time. I have let your teachers know you may need support so someone can check in with you.")
TUTOR_SYSTEM = ('You are a friendly, patient tutor for a Kenyan learner following the Competency Based Curriculum (CBC). Explain step by step in simple language suited to the learner\'s grade. '
                'Guide the learner to find answers instead of just giving final answers to homework. Keep replies under 180 words, use Kenyan examples where helpful, and be encouraging. '
                'Only help with school learning. Never ask for personal details such as phone numbers, addresses or passwords. If the learner seems upset, unsafe or mentions harm, '
                'kindly tell them to speak to a trusted adult or teacher.')


def offline_reply(student, text):
    """No AI key: point to the learner's own curriculum (strands, sub-strands, outcomes) and give study steps."""
    words = {w for w in re.findall(r'[a-zA-Z]{4,}', text.lower())} - {'what', 'this', 'that', 'with', 'about', 'explain', 'please', 'help', 'tell', 'does', 'mean', 'from', 'have', 'there', 'would', 'could'}
    hits = []
    if words:
        q = Q()
        for w in list(words)[:6]:
            q |= Q(name__icontains=w)
        for ss in SubStrand.objects.filter(q, strand__class_level=student.class_level).select_related('strand', 'strand__subject')[:3]:
            hits.append(f'{ss.strand.subject.name}: {ss.strand.name} › {ss.name}')
        if not hits:
            q = Q()
            for w in list(words)[:6]:
                q |= Q(description__icontains=w)
            for lo in LearningOutcome.objects.filter(q, sub_strand__strand__class_level=student.class_level).select_related('sub_strand__strand__subject')[:3]:
                hits.append(f'{lo.sub_strand.strand.subject.name}: {lo.description[:110]}')
    out = 'The AI tutor is not switched on for this school yet, so here is a study plan you can follow now.\n\n'
    if hits:
        out += 'This looks related to your ' + str(student.class_level) + ' work on:\n' + '\n'.join(f'• {h}' for h in hits) + '\n\n'
    out += ('1. Find this topic in your notes or textbook and read it once slowly.\n2. Write the main idea in one sentence in your own words.\n'
            '3. Try two examples without looking at the answer, then check.\n4. Write down what is still unclear and ask your subject teacher; you can also check the ElimuSuite Repository for past papers.')
    return out


def tutor_reply(student, chat):
    last = list(chat.messages.order_by('-created_at', '-pk')[:8])[::-1]
    text = last[-1].text
    if DISTRESS.search(text):
        return SUPPORT_REPLY, True
    if ai_configured():
        convo = '\n'.join(f'{"Learner" if m.from_learner else "Tutor"}: {m.text}' for m in last)
        subject = f' Subject: {chat.subject.name}.' if chat.subject_id else ''
        prompt = f'Learner in {student.class_level}.{subject}\n\nConversation so far:\n{convo}\n\nReply as the tutor to the learner\'s last message.'
        try:
            return complete(prompt, system=TUTOR_SYSTEM, max_tokens=500).strip(), False
        except AIError:
            pass
    return offline_reply(student, text), False


@permission_required('portal.view')
def portal_tutor(request, pk=None):
    guardian = Guardian.objects.filter(user=request.user).first()
    if guardian:
        chats = TutorChat.objects.filter(student__in=guardian.students.all()).select_related('student')
        rows = [[link(reverse('tutor_chat_view', args=[c.pk]), c.title or 'Chat'), c.student.first_name, c.updated_at.strftime('%d %b %H:%M'), c.messages.count()] for c in chats]
        return page(request, kicker='Learning', title="Your children's AI tutor chats", intro='You can read what your children ask the tutor. Only learners can send messages.', nav=PORTAL_NAV, active='portal_tutor',
                    table={'headers': ['Chat', 'Learner', 'Last message', 'Messages'], 'rows': rows, 'empty': 'No chats yet.'})
    student = Student.objects.filter(user=request.user, status='ACTIVE').first()
    if not student:
        return HttpResponseForbidden('The AI tutor is for learners.')
    if not _enabled('ai-tutor'):
        return page(request, kicker='Learning', title='AI tutor', nav=PORTAL_NAV, active='portal_tutor', intro='The AI tutor is switched off for now. Ask your teacher.')
    chat = get_object_or_404(TutorChat, pk=pk, student=student) if pk else None
    if request.method == 'POST':
        text = (request.POST.get('message') or '').strip()[:1000]
        recent = TutorMessage.objects.filter(chat__student=student, from_learner=True, created_at__gte=timezone.now() - timezone.timedelta(hours=1)).count()
        if not text:
            return redirect(request.path)
        if recent >= 40:
            messages.error(request, 'You have asked a lot of questions this hour. Take a short break, then continue.')
            return redirect(request.path)
        if not chat:
            subject = Subject.objects.filter(pk=request.POST.get('subject') or 0).first()
            chat = TutorChat.objects.create(student=student, subject=subject, title=text[:60])
        TutorMessage.objects.create(chat=chat, from_learner=True, text=text)
        reply, flagged = tutor_reply(student, chat)
        TutorMessage.objects.create(chat=chat, from_learner=False, text=reply)
        if flagged and not chat.flagged:
            chat.flagged = True
        chat.save()
        return redirect('portal_tutor_chat', pk=chat.pk)
    subjects = ''.join(f'<option value="{s.pk}">{escape(s.name)}</option>' for s in Subject.objects.order_by('name'))
    body = ''
    if chat:
        for m in chat.messages.all():
            body += (f'<div class="d-flex {"justify-content-end" if m.from_learner else ""} mb-2"><div class="p-2 rounded" style="max-width:85%;background:{"#dcfce7" if m.from_learner else "#f1f5f9"};color:#0f172a;white-space:pre-wrap">'
                     f'{escape(m.text)}</div></div>')
    old = ''.join(f'<a class="d-block small" href="{reverse("portal_tutor_chat", args=[c.pk])}">{escape(c.title or "Chat")}</a>' for c in student.tutor_chats.all()[:8])
    html = (f'<div class="es-card mb-3"><div class="es-card-body"><div class="small text-muted mb-2">Your teachers and parents can read these chats. Never share passwords or personal details. The tutor guides you; it does not replace your teacher.</div>'
            f'<div style="min-height:120px">{body or "<div class=text-muted>Ask a question about what you are learning.</div>"}</div>'
            f'<form method="post" class="d-flex gap-2 mt-3"><input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}">'
            + ('' if chat else f'<select name="subject" class="form-select" style="max-width:170px"><option value="">Any subject</option>{subjects}</select>')
            + '<input name="message" class="form-control" maxlength="1000" placeholder="Type your question…" autocomplete="off" required><button class="btn btn-primary">Ask</button></form></div></div>'
            + (f'<div class="es-card"><div class="es-card-body"><strong class="small">Earlier chats</strong><br>{old}<a class="btn btn-sm btn-soft mt-2" href="{reverse("portal_tutor")}">New chat</a></div></div>' if old or chat else ''))
    return page(request, kicker='Learning', title='AI tutor', intro='Ask for help with your lessons. The tutor explains step by step.', nav=PORTAL_NAV, active='portal_tutor', extra_html=mark_safe(html))


@permission_required('portal.view')
def tutor_chat_view(request, pk):
    """Read-only transcript for a parent of the learner."""
    guardian = Guardian.objects.filter(user=request.user).first()
    chat = get_object_or_404(TutorChat.objects.select_related('student'), pk=pk, student__in=guardian.students.all() if guardian else [])
    body = ''.join(f'<div class="mb-2"><strong>{"Learner" if m.from_learner else "Tutor"}:</strong> <span style="white-space:pre-wrap">{escape(m.text)}</span></div>' for m in chat.messages.all())
    return page(request, kicker='AI tutor', title=chat.title or 'Chat', intro=f'{chat.student.full_name}, {chat.updated_at:%d %b %Y}', nav=PORTAL_NAV, active='portal_tutor',
                extra_html=mark_safe(f'<div class="es-card"><div class="es-card-body">{body}</div></div>'))


# ------------------------------------------------------------------ staff review of chats
@permission_required('learning.manage')
def tutor_chats(request):
    qs = TutorChat.objects.select_related('student', 'student__class_level', 'subject').order_by('-flagged', 'reviewed', '-updated_at')
    if request.GET.get('flagged'):
        qs = qs.filter(flagged=True)
    rows = [[badge('Needs a check-in', 'bad') if c.flagged and not c.reviewed else badge('Reviewed', 'ok') if c.reviewed else '', link(reverse('tutor_chat_staff', args=[c.pk]), c.title or 'Chat'),
             c.student.full_name, str(c.student.class_level), c.subject.name if c.subject_id else '—', c.messages.count(), c.updated_at.strftime('%d %b %H:%M')] for c in qs[:300]]
    flagged = TutorChat.objects.filter(flagged=True, reviewed=False).count()
    return page(request, kicker='Teaching', title='AI tutor chats', intro='What learners ask the tutor. Chats where a learner may need support are listed first so a teacher or counsellor can check in kindly.',
                nav=TOOL_NAV, active='tutor_chats', kpis=[('Chats', TutorChat.objects.count()), ('Need a check-in', flagged, '#dc2626' if flagged else None)],
                actions=[('?flagged=1', 'Only flagged', 'btn btn-soft btn-sm')], table={'headers': ['', 'Chat', 'Learner', 'Class', 'Subject', 'Messages', 'Last'], 'rows': rows, 'numeric': {5}, 'empty': 'No tutor chats yet.'})


@permission_required('learning.manage')
def tutor_chat_staff(request, pk):
    chat = get_object_or_404(TutorChat.objects.select_related('student', 'student__class_level'), pk=pk)
    if request.method == 'POST':
        chat.reviewed = True
        chat.save(update_fields=['reviewed', 'updated_at'])
        return redirect('tutor_chats')
    body = ''.join(f'<div class="mb-2"><strong>{"Learner" if m.from_learner else "Tutor"}</strong> <span class="small text-muted">{timezone.localtime(m.created_at):%d %b %H:%M}</span><br><span style="white-space:pre-wrap">{escape(m.text)}</span></div>' for m in chat.messages.all())
    form = f'<form method="post" class="mt-3"><input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}"><button class="btn btn-primary btn-sm">Mark as reviewed</button></form>' if not chat.reviewed else ''
    return page(request, kicker='AI tutor chat', title=chat.title or 'Chat', intro=f'{chat.student.full_name} ({chat.student.class_level}). Treat this conversation as confidential.', nav=TOOL_NAV, active='tutor_chats',
                extra_html=mark_safe(f'<div class="es-card"><div class="es-card-body">{body}{form}</div></div>'))
