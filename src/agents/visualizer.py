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
FIGURE_KINDS = ('orbit', 'space_scene', 'timeline', 'hierarchy', 'chart', 'network', 'flow')


class FigureError(ValueError):
    def __init__(self, code, path):
        super().__init__(code)
        self.code = code
        self.path = path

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

def _check(value, required, optional=(), *, path):
    if not isinstance(value, dict):
        raise FigureError('expected_object', path)
    for field in required:
        if field not in value:
            raise FigureError('missing_field', f'{path}.{field}' if path else field)
    if value.keys() - set(required) - set(optional):
        raise FigureError('unexpected_field', path)

def _text(s, limit=200, *, path):
    unsafe = r'<[^>]*>|(?:https?://|www\.|file:|javascript:|data:|[a-z]:[\\/]|\\\\|(?:^|\s)(?:\.{1,2}[\\/]|~/|/[^\s]+))'
    if (
        not isinstance(s, str)
        or not s.strip()
        or len(s) > limit
        or re.search(unsafe, s, re.I)
        or any(ord(c) < 32 and c not in '\n\t' for c in s)
    ):
        raise FigureError('text', path)

def _id(s, path):
    if not isinstance(s, str) or not re.fullmatch('[A-Za-z0-9_-]{1,64}', s):
        raise FigureError('id', path)

def _item(item, path, extra=()):
    _check(item, ('id', 'label'), ('detail', 'tone', 'citations', *extra), path=path)
    _id(item['id'], path + '.id')
    _text(item['label'], 100, path=path + '.label')
    if 'detail' in item:
        _text(item['detail'], 500, path=path + '.detail')
    if 'tone' in item and (type(item['tone']) is not int or not 0 <= item['tone'] <= 5):
        raise FigureError('tone', path + '.tone')

def _array(value, maximum=MAX_ITEMS, minimum=1, *, path):
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise FigureError('array', path)

def _number(value, path):
    if type(value) not in (int, float) or abs(value) > 1000000000000000 or not math.isfinite(value):
        raise FigureError('number', path)

def _unique(items, path):
    ids = [x['id'] for x in items]
    if len(ids) != len(set(ids)):
        raise FigureError('duplicate', path)
    return set(ids)

def _date(value, path):
    if not isinstance(value, str) or not re.fullmatch('\\d{4}(?:-\\d{2}(?:-\\d{2})?)?', value):
        raise FigureError('date', path)
    parts = list(map(int, value.split('-')))
    try:
        datetime.date(parts[0], parts[1] if len(parts) > 1 else 1, parts[2] if len(parts) > 2 else 1)
    except ValueError:
        raise FigureError('date', path) from None

def _acyclic(nodes, edges, path):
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
        raise FigureError('cycle', path)

def validate_figure(f, anchors, citation_numbers=frozenset()):
    _check(f, ('id', 'kind', 'title', 'summary', 'data'), ('section_line', 'theme', 'note'), path='')
    _id(f['id'], 'id')
    _text(f['title'], 100, path='title')
    _text(f['summary'], 500, path='summary')
    if 'note' in f:
        _text(f['note'], 300, path='note')
    if f.get('theme', 'atlas') not in ('atlas', 'cosmos', 'field', 'ink'):
        raise FigureError('theme', 'theme')
    if 'section_line' in f and (type(f['section_line']) is not int or f['section_line'] not in anchors):
        raise FigureError('anchor', 'section_line')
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
    elif isinstance(k, str) and k in validators:
        validators[k](d)
    else:
        raise FigureError('kind', 'kind')
    _verify_evidence(d, citation_numbers)
    return f

def _validate_orbit(d, space_scene=False):
    _check(d, ('center', 'rings', 'objects', 'layout') if space_scene else ('center', 'rings', 'objects'), path='data')
    _item(d['center'], 'data.center')
    _array(d['rings'], 12, path='data.rings')
    _array(d['objects'], path='data.objects')
    for index, ring in enumerate(d['rings']):
        path = f'data.rings[{index}]'
        _check(ring, ('id',), ('label',), path=path)
        _id(ring['id'], path + '.id')
        if 'label' in ring:
            _text(ring['label'], 100, path=path + '.label')
    rings = _unique(d['rings'], 'data.rings')
    for index, item in enumerate(d['objects']):
        path = f'data.objects[{index}]'
        _item(item, path, ('ring', 'angle', 'appearance'))
        if not isinstance(item.get('ring'), str) or item['ring'] not in rings:
            raise FigureError('ring', path + '.ring')
        if 'angle' in item:
            _number(item['angle'], path + '.angle')
            if not 0 <= item['angle'] < 360:
                raise FigureError('angle', path + '.angle')
        if 'appearance' in item and item['appearance'] not in ('rocky', 'gas', 'ice', 'ringed'):
            raise FigureError('appearance', path + '.appearance')
    _unique([d['center'], *d['objects']], 'data.objects')

def _validate_space_scene(d):
    if not isinstance(d, dict):
        raise FigureError('fields', 'data')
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
        raise FigureError('layout', 'data.layout')
    _check(d, ('layout', 'target', 'morphology', 'features'), path='data')
    _text(d['target'], 100, path='data.target')
    morphologies, roles = choices[layout]
    if d['morphology'] not in morphologies:
        raise FigureError('morphology', 'data.morphology')
    _array(d['features'], 12, path='data.features')
    for index, item in enumerate(d['features']):
        path = f'data.features[{index}]'
        _item(item, path, ('role', 'placement'))
        if item.get('role') not in roles:
            raise FigureError('role', path + '.role')
        if 'placement' in item and item['placement'] not in (
            'center', 'top', 'top_right', 'right', 'bottom_right', 'bottom',
            'bottom_left', 'left', 'top_left',
        ):
            raise FigureError('placement', path + '.placement')
    _unique(d['features'], 'data.features')

def _validate_timeline(d):
    _check(d, ('scale', 'events'), path='data')
    if d['scale'] not in ('sequence', 'calendar'):
        raise FigureError('scale', 'data.scale')
    _array(d['events'], path='data.events')
    for index, item in enumerate(d['events']):
        path = f'data.events[{index}]'
        _item(item, path, ('start', 'end', 'group'))
        for field in ('start', 'end'):
            if field in item:
                _date(item[field], f'{path}.{field}')
        if 'end' in item and ('start' not in item or item['end'].ljust(10, '0') < item['start'].ljust(10, '0')):
            raise FigureError('range', path + '.end')
        if 'group' in item:
            _text(item['group'], 100, path=path + '.group')
    _unique(d['events'], 'data.events')

def _validate_graph(d, k):
    _check(d, ('nodes', 'edges'), path='data')
    _array(d['nodes'], path='data.nodes')
    _array(d['edges'], MAX_EDGES, 0, path='data.edges')
    for index, item in enumerate(d['nodes']):
        path = f'data.nodes[{index}]'
        _item(item, path)
    ids = _unique(d['nodes'], 'data.nodes')
    forward = []
    for index, edge in enumerate(d['edges']):
        path = f'data.edges[{index}]'
        _check(edge, ('id', 'source', 'target', 'label'), ('detail', 'citations', 'directed' if k == 'network' else 'back'), path=path)
        _id(edge['id'], path + '.id')
        _text(edge['label'], 100, path=path + '.label')
        if 'detail' in edge:
            _text(edge['detail'], 500, path=path + '.detail')
        if any(not isinstance(edge[key], str) or edge[key] not in ids for key in ('source', 'target')):
            raise FigureError('edge', path)
        flag = 'directed' if k == 'network' else 'back'
        if flag in edge and type(edge[flag]) is not bool:
            raise FigureError('flag', f'{path}.{flag}')
        if not edge.get('back', False):
            forward.append((edge['source'], edge['target']))
    if ids & _unique(d['edges'], 'data.edges'):
        raise FigureError('duplicate', 'data.edges')
    if k == 'flow':
        _acyclic(ids, forward, 'data.edges')

def _validate_hierarchy(d):
    _check(d, ('nodes',), path='data')
    _array(d['nodes'], path='data.nodes')
    for index, item in enumerate(d['nodes']):
        path = f'data.nodes[{index}]'
        _item(item, path, ('parent', 'evidence_label'))
    ids = _unique(d['nodes'], 'data.nodes')
    roots = [x for x in d['nodes'] if 'parent' not in x]
    if len(roots) != 1:
        raise FigureError('root', 'data.nodes')
    parents = {x['id']: x['parent'] for x in d['nodes'] if 'parent' in x}
    if any(not isinstance(v, str) or v not in ids for v in parents.values()):
        raise FigureError('parent', 'data.nodes')
    _acyclic(ids, [(v, k) for k, v in parents.items()], 'data.nodes')
    for node in ids:
        depth = 0
        while node in parents:
            node = parents[node]
            depth += 1
            if depth > 12:
                raise FigureError('depth', 'data.nodes')

def _validate_chart(d):
    _check(d, ('mode', 'x_label', 'y_label', 'series'), ('unit',), path='data')
    if d['mode'] not in ('bar', 'line', 'scatter'):
        raise FigureError('mode', 'data.mode')
    for field in ('x_label', 'y_label'):
        _text(d[field], 100, path=f'data.{field}')
    if 'unit' in d:
        _text(d['unit'], 50, path='data.unit')
    _array(d['series'], 12, path='data.series')
    targets = []
    for index, s in enumerate(d['series']):
        path = f'data.series[{index}]'
        _check(s, ('id', 'label', 'points'), path=path)
        _id(s['id'], path + '.id')
        _text(s['label'], 100, path=path + '.label')
        _array(s['points'], path=path + '.points')
        targets.append(s)
        for point_index, p in enumerate(s['points']):
            point_path = f'{path}.points[{point_index}]'
            _check(p, ('id', 'label', 'y'), ('x', 'low', 'high', 'detail', 'citations'), path=point_path)
            _id(p['id'], point_path + '.id')
            _text(p['label'], 100, path=point_path + '.label')
            targets.append(p)
            if 'detail' in p:
                _text(p['detail'], 500, path=point_path + '.detail')
            # Category axes use the verified label. Some models repeat it in x.
            if d['mode'] != 'scatter' and 'x' in p and (p['x'] is None or p['x'] == p['label']):
                del p['x']
            if 'x' in p:
                _number(p['x'], point_path + '.x')
            elif d['mode'] == 'scatter':
                raise FigureError('x', point_path + '.x')
            if p['y'] is not None:
                _number(p['y'], point_path + '.y')
            if ('low' in p) != ('high' in p):
                raise FigureError('interval', point_path)
            if 'low' in p:
                _number(p['low'], point_path + '.low')
                _number(p['high'], point_path + '.high')
                if p['y'] is None or not p['low'] <= p['y'] <= p['high']:
                    raise FigureError('interval', point_path)
    if len(targets) > MAX_ITEMS:
        raise FigureError('count', 'data.series')
    _unique(targets, 'data.series')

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
            _text(item['evidence_label'], 18, path='evidence_label')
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


def _resolve_placement(figure, anchors, anchor_ids):
    """Only publish a line from the report. An unplaced figure uses the reader's end slot."""
    if not isinstance(figure, dict):
        return figure, None
    figure = figure.copy()
    if 'section_title' in figure:
        title = figure.pop('section_title')
        matches = [h['line'] for h in anchors if h['title'] == title]
        if len(matches) == 1:
            figure['section_line'] = matches[0]
            return figure, None
        if type(figure.get('section_line')) is int and figure['section_line'] in matches:
            return figure, None
        figure.pop('section_line', None)
        return figure, 'section_title'
    if 'section_line' in figure:
        line = figure['section_line']
        if type(line) is not int or line not in anchor_ids:
            del figure['section_line']
            return figure, 'section_line'
    return figure, None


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
        for index, figure in enumerate(output.figures):
            figure, unplaced = _resolve_placement(figure, anchors, anchor_ids)
            kind = figure.get('kind') if isinstance(figure, dict) else None
            kind = kind if kind in FIGURE_KINDS else 'unknown'
            if unplaced:
                logger.info('visualizer_unplaced run_id=%s kind=%s code=anchor path=figures[%d].%s',
                            run_id, kind, index, unplaced)
            try:
                figure = validate_figure(figure, anchor_ids, citation_numbers)
                if figure['id'] in seen:
                    raise FigureError('duplicate', 'id')
                seen.add(figure['id'])
                valid.append(figure)
            except FigureError as exc:
                path = f'figures[{index}]' + (f'.{exc.path}' if exc.path else '')
                logger.warning('visualizer_rejected run_id=%s kind=%s code=%s path=%s',
                               run_id, kind, exc.code, path)
        status = 'ready' if valid else 'empty' if not output.figures else 'failed'
        logger.info('visualizer run_id=%s status=%s figures=%d rejected=%d', run_id, status, len(valid), len(output.figures) - len(valid))
        return {'version': 1, 'status': status, 'figures': valid}
    except Exception as exc:
        logger.warning('visualizer_failed run_id=%s type=%s', run_id, type(exc).__name__)
        return {'version': 1, 'status': 'failed', 'figures': []}
