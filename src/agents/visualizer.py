from __future__ import annotations
import datetime
import logging
import math
import re
from typing import Any
from pydantic import BaseModel, ConfigDict
from src.infrastructure.diagnostics import diagnostic_context
from src.integrations.model import structured

logger = logging.getLogger('tufa.agent.visualizer')
MAX_FIGURES = 8
MAX_ITEMS = 60
MAX_EDGES = 120
MAX_INPUT = 24000
MAX_QUESTION = 6000

class Output(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    version: int
    figures: list[Any]

def headings(markdown):
    result, fence, references = ([], None, False)
    for n, line in enumerate(markdown.splitlines(), 1):
        marker = re.match('^ {0,3}(`{3,}|~{3,})', line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence:
            continue
        match = re.match('^ {0,3}#{1,6}\\s+(.+?)\\s*#*\\s*$', line)
        if match:
            title = match.group(1).strip()
            if re.match('^(参考文献|参考资料|引用文献|references|bibliography)\\s*$', title, re.I):
                references = True
            if not references:
                result.append({'line': n, 'title': title[:160]})
    return result[:100]

def _check(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() or value.keys() - set(required) - set(optional):
        raise ValueError('fields')

def _text(s, limit=200):
    unsafe = r'<[^>]*>|(?:https?://|www\.|file:|javascript:|data:|[a-z]:[\\/]|\\\\|(?:^|\s)(?:\.{1,2}[\\/]|~/|/[^\s]+))'
    if (
        not isinstance(s, str)
        or not s.strip()
        or len(s) > limit
        or re.search(unsafe, s, re.I)
        or any(ord(c) < 32 and c not in '\n\t' for c in s)
    ):
        raise ValueError('text')

def _id(s):
    if not isinstance(s, str) or not re.fullmatch('[A-Za-z0-9_-]{1,64}', s):
        raise ValueError('id')

def _item(item, extra=()):
    _check(item, ('id', 'label'), ('detail', 'tone', 'citations', *extra))
    _id(item['id'])
    _text(item['label'], 100)
    if 'detail' in item:
        _text(item['detail'], 500)
    if 'tone' in item and (type(item['tone']) is not int or not 0 <= item['tone'] <= 5):
        raise ValueError('tone')

def _array(value, maximum=MAX_ITEMS, minimum=1):
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ValueError('array')

def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > 1000000000000000.0:
        raise ValueError('number')

def _unique(items):
    ids = [x['id'] for x in items]
    if len(ids) != len(set(ids)):
        raise ValueError('duplicate')
    return set(ids)

def _date(value):
    if not isinstance(value, str) or not re.fullmatch('\\d{4}(?:-\\d{2}(?:-\\d{2})?)?', value):
        raise ValueError('date')
    parts = list(map(int, value.split('-')))
    datetime.date(parts[0], parts[1] if len(parts) > 1 else 1, parts[2] if len(parts) > 2 else 1)

def _acyclic(nodes, edges):
    incoming = {n: 0 for n in nodes}
    outgoing = {n: [] for n in nodes}
    for a, b in edges:
        incoming[b] += 1
        outgoing[a].append(b)
    queue = [n for n in nodes if incoming[n] == 0]
    seen = 0
    while queue:
        node = queue.pop()
        seen += 1
        for child in outgoing[node]:
            incoming[child] -= 1
            if incoming[child] == 0:
                queue.append(child)
    if seen != len(nodes):
        raise ValueError('cycle')

def validate_figure(f, anchors, citation_numbers=frozenset()):
    _check(f, ('id', 'kind', 'title', 'summary', 'data'), ('section_line', 'theme', 'note'))
    _id(f['id'])
    _text(f['title'], 100)
    _text(f['summary'], 500)
    if 'note' in f:
        _text(f['note'], 300)
    if f.get('theme', 'atlas') not in ('atlas', 'cosmos', 'field', 'ink'):
        raise ValueError('theme')
    if 'section_line' in f and (type(f['section_line']) is not int or f['section_line'] not in anchors):
        raise ValueError('anchor')
    d = f['data']
    k = f['kind']
    validators = {
        'orbit': _validate_orbit,
        'space_scene': _validate_space_scene,
        'timeline': _validate_timeline,
        'hierarchy': _validate_hierarchy,
        'chart': _validate_chart,
    }
    if k in ('network', 'flow'):
        _validate_graph(d, k)
    elif k in validators:
        validators[k](d)
    else:
        raise ValueError('kind')
    _verify_evidence(d, citation_numbers)
    return f

def _validate_orbit(d, space_scene=False):
    _check(d, ('center', 'rings', 'objects', 'layout') if space_scene else ('center', 'rings', 'objects'))
    _item(d['center'])
    _array(d['rings'], 12)
    _array(d['objects'])
    for ring in d['rings']:
        _check(ring, ('id',), ('label',))
        _id(ring['id'])
        if 'label' in ring:
            _text(ring['label'], 100)
    rings = _unique(d['rings'])
    for item in d['objects']:
        _item(item, ('ring', 'angle', 'appearance'))
        if item.get('ring') not in rings:
            raise ValueError('ring')
        if 'angle' in item:
            _number(item['angle'])
            if not 0 <= item['angle'] < 360:
                raise ValueError('angle')
        if 'appearance' in item and item['appearance'] not in ('rocky', 'gas', 'ice', 'ringed'):
            raise ValueError('appearance')
    _unique([d['center'], *d['objects']])

def _validate_space_scene(d):
    if not isinstance(d, dict):
        raise ValueError('fields')
    layout = d.get('layout')
    if layout == 'orbit':
        _validate_orbit(d, space_scene=True)
        return
    choices = {
        'galaxy': (('spiral', 'barred_spiral', 'elliptical', 'irregular'),
                   ('core', 'disk', 'bar', 'spiral_arm', 'dust_lane', 'halo', 'star_forming_region', 'companion')),
        'nebula': (('diffuse', 'shell', 'bipolar', 'filamentary'),
                   ('cloud', 'cavity', 'shell', 'lobe', 'filament', 'ionization_front', 'star')),
    }
    if layout not in ('galaxy', 'nebula'):
        raise ValueError('layout')
    _check(d, ('layout', 'target', 'morphology', 'features'))
    _text(d['target'], 100)
    morphologies, roles = choices[layout]
    if d['morphology'] not in morphologies:
        raise ValueError('morphology')
    _array(d['features'], 12)
    for item in d['features']:
        _item(item, ('role', 'placement'))
        if item.get('role') not in roles:
            raise ValueError('role')
        if 'placement' in item and item['placement'] not in (
            'center', 'top', 'top_right', 'right', 'bottom_right', 'bottom',
            'bottom_left', 'left', 'top_left',
        ):
            raise ValueError('placement')
    _unique(d['features'])

def _validate_timeline(d):
    _check(d, ('scale', 'events'))
    if d['scale'] not in ('sequence', 'calendar'):
        raise ValueError('scale')
    _array(d['events'])
    for item in d['events']:
        _item(item, ('start', 'end', 'group'))
        for field in ('start', 'end'):
            if field in item:
                _date(item[field])
        if 'end' in item and ('start' not in item or item['end'].ljust(10, '0') < item['start'].ljust(10, '0')):
            raise ValueError('range')
        if 'group' in item:
            _text(item['group'], 100)
    _unique(d['events'])

def _validate_graph(d, k):
    _check(d, ('nodes', 'edges'))
    _array(d['nodes'])
    _array(d['edges'], MAX_EDGES, 0)
    for item in d['nodes']:
        _item(item)
    ids = _unique(d['nodes'])
    forward = []
    for edge in d['edges']:
        _check(edge, ('id', 'source', 'target', 'label'), ('detail', 'citations', 'directed' if k == 'network' else 'back'))
        _id(edge['id'])
        _text(edge['label'], 100)
        if 'detail' in edge:
            _text(edge['detail'], 500)
        if edge['source'] not in ids or edge['target'] not in ids:
            raise ValueError('edge')
        flag = 'directed' if k == 'network' else 'back'
        if flag in edge and type(edge[flag]) is not bool:
            raise ValueError('flag')
        if not edge.get('back', False):
            forward.append((edge['source'], edge['target']))
    if ids & _unique(d['edges']):
        raise ValueError('duplicate')
    if k == 'flow':
        _acyclic(ids, forward)

def _validate_hierarchy(d):
    _check(d, ('nodes',))
    _array(d['nodes'])
    for item in d['nodes']:
        _item(item, ('parent', 'evidence_label'))
    ids = _unique(d['nodes'])
    roots = [x for x in d['nodes'] if 'parent' not in x]
    if len(roots) != 1:
        raise ValueError('root')
    parents = {x['id']: x['parent'] for x in d['nodes'] if 'parent' in x}
    if any((v not in ids for v in parents.values())):
        raise ValueError('parent')
    _acyclic(ids, [(v, k) for k, v in parents.items()])
    for node in ids:
        depth = 0
        while node in parents:
            node = parents[node]
            depth += 1
            if depth > 12:
                raise ValueError('depth')

def _validate_chart(d):
    _check(d, ('mode', 'x_label', 'y_label', 'series'), ('unit',))
    if d['mode'] not in ('bar', 'line', 'scatter'):
        raise ValueError('mode')
    for field in ('x_label', 'y_label'):
        _text(d[field], 100)
    if 'unit' in d:
        _text(d['unit'], 50)
    _array(d['series'], 12)
    targets = []
    for s in d['series']:
        _check(s, ('id', 'label', 'points'))
        _id(s['id'])
        _text(s['label'], 100)
        _array(s['points'])
        targets.append(s)
        for p in s['points']:
            _check(p, ('id', 'label', 'y'), ('x', 'low', 'high', 'detail', 'citations'))
            _id(p['id'])
            _text(p['label'], 100)
            targets.append(p)
            if 'detail' in p:
                _text(p['detail'], 500)
            if 'x' in p:
                _number(p['x'])
            elif d['mode'] == 'scatter':
                raise ValueError('x')
            if p['y'] is not None:
                _number(p['y'])
            if ('low' in p) != ('high' in p):
                raise ValueError('interval')
            if 'low' in p:
                _number(p['low'])
                _number(p['high'])
                if p['y'] is None or not p['low'] <= p['y'] <= p['high']:
                    raise ValueError('interval')
    if len(targets) > MAX_ITEMS:
        raise ValueError('count')
    _unique(targets)

def _published_citations(markdown):
    parts = re.split(r'^## 参考文献[ \t]*\r?$', markdown, flags=re.M)
    if len(parts) < 2:
        return set()
    body = '\n'.join(parts[:-1])
    cited = set(re.findall(r'\\\[(\d{1,8})\\\]', body))
    listed = set(re.findall(r'^- \\\[(\d{1,8})\\\] ', parts[-1], re.M))
    return {int(number) for number in cited & listed if int(number) > 0}


def _check_item_evidence(item, allowed):
    # Drop an ungrounded annotation as a unit, keeping the usable figure.
    numbers = item.get('citations')
    if not (isinstance(numbers, list) and 1 <= len(numbers) <= 8
            and all(type(n) is int and n in allowed for n in numbers)):
        item.pop('citations', None)
        item.pop('evidence_label', None)
        return
    item['citations'] = list(dict.fromkeys(numbers))
    if 'evidence_label' in item:
        try:
            _text(item['evidence_label'], 18)
        except ValueError:
            del item['evidence_label']


def _verify_evidence(data, allowed):
    for key in ('nodes', 'edges', 'objects', 'events', 'features'):
        for item in data.get(key, []):
            _check_item_evidence(item, allowed)
    if 'center' in data:
        _check_item_evidence(data['center'], allowed)
    for series in data.get('series', []):
        for point in series['points']:
            _check_item_evidence(point, allowed)


def generate(markdown, model_options=None, *, question=''):
    if not markdown.strip():
        return {'version': 1, 'status': 'empty', 'figures': []}
    run_id = diagnostic_context().get('run_id', 'na')
    anchors = headings(markdown)
    separator = '\n…\n'
    if len(markdown) > MAX_INPUT:
        chunk = (MAX_INPUT - 2 * len(separator)) // 3
        middle = len(markdown) // 2 - chunk // 2
        sample = separator.join((markdown[:chunk], markdown[middle:middle + chunk], markdown[-chunk:]))
    else:
        sample = markdown
    if len(question) > MAX_QUESTION:
        head = (MAX_QUESTION - len(separator)) // 2
        tail = MAX_QUESTION - len(separator) - head
        question = separator.join((question[:head], question[-tail:]))
    try:
        output = structured('literature/visualizer', {'question': question, 'report': sample, 'headings': anchors}, Output, model_options=model_options or {}, max_attempts=1)
        if output.version != 1 or len(output.figures) > MAX_FIGURES:
            raise ValueError('envelope')
        valid = []
        seen = set()
        anchor_ids = {x['line'] for x in anchors}
        citation_numbers = _published_citations(markdown)
        for figure in output.figures:
            try:
                figure = validate_figure(figure, anchor_ids, citation_numbers)
                if figure['id'] in seen:
                    raise ValueError('duplicate')
                seen.add(figure['id'])
                valid.append(figure)
            except (ValueError, TypeError, KeyError, RecursionError):
                continue
        status = 'ready' if valid else 'empty' if not output.figures else 'failed'
        logger.info('visualizer run_id=%s status=%s figures=%d rejected=%d', run_id, status, len(valid), len(output.figures) - len(valid))
        return {'version': 1, 'status': status, 'figures': valid}
    except Exception as exc:
        logger.warning('visualizer_failed run_id=%s type=%s', run_id, type(exc).__name__)
        return {'version': 1, 'status': 'failed', 'figures': []}
