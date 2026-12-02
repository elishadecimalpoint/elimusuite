"""Optional AI drafting. Works with Anthropic (default) or any OpenAI-compatible API.

Configure in .env:
    AI_PROVIDER=anthropic          # or "openai"
    AI_API_KEY=...                 # without a key the feature reports itself as disabled
    AI_MODEL=claude-sonnet-5-5     # any model your provider offers
    AI_BASE_URL=                   # optional, for OpenAI-compatible gateways

Drafts are never saved automatically: a teacher reviews and imports them.
"""
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class AIError(Exception):
    pass


def ai_configured():
    return bool(os.environ.get('AI_API_KEY', '').strip())


def complete(prompt, system='', max_tokens=2500):
    key = os.environ.get('AI_API_KEY', '').strip()
    if not key:
        raise AIError('AI drafting is not configured. Add AI_API_KEY to the server .env file.')
    provider = os.environ.get('AI_PROVIDER', 'anthropic').strip().lower()
    model = os.environ.get('AI_MODEL', '').strip()
    if provider == 'anthropic':
        url = (os.environ.get('AI_BASE_URL') or 'https://api.anthropic.com').rstrip('/') + '/v1/messages'
        body = {'model': model or 'claude-sonnet-5-5', 'max_tokens': max_tokens, 'system': system,
                'messages': [{'role': 'user', 'content': prompt}]}
        headers = {'x-api-key': key, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'}
    else:
        url = (os.environ.get('AI_BASE_URL') or 'https://api.openai.com/v1').rstrip('/') + '/chat/completions'
        body = {'model': model or 'gpt-4o-mini', 'max_tokens': max_tokens,
                'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': prompt}]}
        headers = {'Authorization': f'Bearer {key}', 'content-type': 'application/json'}
    req = Request(url, data=json.dumps(body).encode(), headers=headers, method='POST')
    try:
        with urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode())
    except HTTPError as exc:
        raise AIError(f'AI provider returned HTTP {exc.code}: {exc.read().decode(errors="replace")[:300]}')
    except (URLError, TimeoutError) as exc:
        raise AIError(f'Could not reach the AI provider: {exc}')
    if provider == 'anthropic':
        return ''.join(part.get('text', '') for part in data.get('content', []) if part.get('type') == 'text')
    return data['choices'][0]['message']['content']


QUESTION_SYSTEM = (
    'You write assessment questions for Kenyan CBC learners. Reply with JSON only: '
    '{"questions":[{"type":"SINGLE|MULTI|TRUE_FALSE|SHORT|NUMBER|ESSAY","text":"...","options":["..."],'
    '"correct":[...],"marks":1,"explanation":"..."}]}. For SINGLE/TRUE_FALSE "correct" holds one zero-based '
    'option index; MULTI holds several indices; SHORT holds accepted answers as strings; NUMBER holds [value, tolerance]; '
    'ESSAY has an empty list. Questions must be age-appropriate, unambiguous and factually correct.'
)


def draft_questions(*, subject, class_name, topic, count=5, kinds='SINGLE', difficulty='medium'):
    count = max(1, min(int(count), 20))
    prompt = (f'Learning area: {subject}\nClass: {class_name}\nTopic / learning outcome: {topic}\n'
              f'Number of questions: {count}\nQuestion types to use: {kinds}\nDifficulty: {difficulty}\n'
              'Return the JSON object now.')
    text = complete(prompt, system=QUESTION_SYSTEM)
    match = re.search(r'\{.*\}', text, re.S)
    if not match:
        raise AIError('The AI reply did not contain JSON. Try again.')
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise AIError(f'The AI reply was not valid JSON ({exc}). Try again.')
    if not isinstance(data.get('questions'), list) or not data['questions']:
        raise AIError('The AI reply had no questions.')
    return data, text


def draft_text(purpose, prompt):
    system = {
        'lesson_plan': 'You help Kenyan CBC teachers write concise lesson plans with outcomes, inquiry question, '
                       'resources, introduction, development steps, conclusion and assessment. Plain text.',
        'remark': 'You write short, specific, encouraging report card remarks (max 40 words) for Kenyan learners. '
                  'Never invent facts beyond those given.',
    }.get(purpose, 'You are a helpful assistant for a Kenyan school.')
    return complete(prompt, system=system, max_tokens=1200)
