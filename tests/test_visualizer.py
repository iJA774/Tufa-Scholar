import os
import copy
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError
from src.agents.visualizer import Output, generate, headings
from src.persistence import repository as repo
from src.persistence.storage import initialize_storage
from apps.worker.__main__ import run_once
from apps.api.main import report_visualization, retry_report_visualization


class VisualizerTests(unittest.TestCase):
    def test_node_evidence_only_links_published_citations(self):
        markdown = '# Study\nObserved result \\[1\\]. Another finding \\[2\\].\n\n## 参考文献\n\n- \\[1\\] Source\n- \\[3\\] Uncited'
        nodes = [{'id': 'root', 'label': 'Studies'}]
        for name, citations in [('ok', [1, 1]), ('body_only', [2]), ('listed_only', [3]),
                                ('mixed', [1, 4]), ('boolean', [True]), ('legacy', None)]:
            node = {'id': name, 'parent': 'root', 'label': name}
            if citations is not None:
                node.update(citations=citations, evidence_label='摘要报告了结果')
            nodes.append(node)
        figure = {'id': 'tree', 'kind': 'hierarchy', 'title': 'Studies', 'summary': 'Findings',
                  'data': {'nodes': nodes}}
        with patch('src.agents.visualizer.structured', return_value=Output(version=1, figures=[figure])):
            result = generate(markdown)
        self.assertEqual(result['status'], 'ready')
        root, valid, *others = result['figures'][0]['data']['nodes']
        self.assertNotIn('citations', root)
        self.assertEqual(valid['citations'], [1])
        self.assertEqual(valid['evidence_label'], '摘要报告了结果')
        for node in others:
            self.assertNotIn('citations', node)
            self.assertNotIn('evidence_label', node)

    def test_space_scene_layouts_and_legacy_orbit(self):
        from src.agents.visualizer import validate_figure

        orbit = {'center': {'id': 'star', 'label': 'TRAPPIST-1'},
                 'rings': [{'id': 'b'}], 'objects': [{'id': 'planet', 'label': 'b', 'ring': 'b'}]}
        scenes = [
            ('orbit', orbit),
            ('space_scene', {'layout': 'orbit', **orbit}),
            ('space_scene', {'layout': 'galaxy', 'target': 'M51', 'morphology': 'spiral',
                             'features': [{'id': 'arm', 'label': 'Arm', 'role': 'spiral_arm', 'placement': 'left'}]}),
            ('space_scene', {'layout': 'nebula', 'target': 'Cas A', 'morphology': 'shell',
                             'features': [{'id': 'shell', 'label': 'Shell', 'role': 'shell'}]}),
        ]
        for kind, data in scenes:
            figure = {'id': 'scene', 'kind': kind, 'title': 'Scene', 'summary': 'Structure', 'data': data}
            with self.subTest(kind=kind, data=data):
                self.assertEqual(validate_figure(figure, set()), figure)

    def test_space_scene_rejects_invalid_structure_and_unsafe_content(self):
        from src.agents.visualizer import validate_figure

        figure = {'id': 'scene', 'kind': 'space_scene', 'title': 'Scene', 'summary': 'Structure',
                  'data': {'layout': 'galaxy', 'target': 'M51', 'morphology': 'spiral',
                           'features': [{'id': 'arm', 'label': 'Arm', 'role': 'spiral_arm'}]}}
        mutations = [
            lambda d: d.update(layout='unknown'),
            lambda d: d.update(target=' '),
            lambda d: d.update(target='https://example.org/image'),
            lambda d: d.update(morphology='shell'),
            lambda d: d.update(features=[]),
            lambda d: d.update(features=[{'id': str(i), 'label': 'A', 'role': 'core'} for i in range(13)]),
            lambda d: d['features'].append(copy.deepcopy(d['features'][0])),
            lambda d: d['features'][0].update(role='cloud'),
            lambda d: d['features'][0].pop('role'),
            lambda d: d['features'][0].update(placement='north'),
            lambda d: d['features'][0].update(x=0.5),
            lambda d: d.update(image='example'),
        ]
        for mutate in mutations:
            invalid = copy.deepcopy(figure)
            mutate(invalid['data'])
            with self.subTest(data=invalid['data']), self.assertRaises(ValueError):
                validate_figure(invalid, set())

    def test_version_type_is_strict(self):
        for version in ('1', True, 1.0):
            with self.subTest(version=version), self.assertRaises(ValidationError):
                Output(version=version, figures=[])

    def test_partial_validation_and_anchors(self):
        markdown = '# Main\n' + 'text ' * 40 + '\n```\n## Hidden\n```\n## Section\ntext\n## References\nrefs'
        self.assertEqual([h['line'] for h in headings(markdown)], [1, 6])
        valid = {'id':'t', 'kind':'timeline', 'title':'History', 'summary':'Events', 'section_line':6,
                 'data':{'scale':'calendar','events':[{'id':'e','label':'Event','start':'2020-02'}]}}
        invalid = dict(valid, id='bad', title='<script>')
        with patch('src.agents.visualizer.structured', return_value=Output(version=1, figures=[valid, invalid])):
            result = generate(markdown)
        self.assertEqual(result['status'], 'ready')
        self.assertEqual(result['figures'], [valid])
        with patch('src.agents.visualizer.structured', return_value=Output(version=1, figures=[invalid])):
            self.assertEqual(generate(markdown)['status'], 'failed')
        with patch('src.agents.visualizer.structured', return_value=Output(version=1, figures=[])):
            self.assertEqual(generate(markdown)['status'], 'empty')

    def test_long_report_sampling_respects_input_limit(self):
        from src.agents.visualizer import MAX_INPUT, MAX_QUESTION

        report = '# Heading\n' + 'x' * (MAX_INPUT * 2)
        instruction = 'Place one diagram in each of the first three sections.'
        question = 'Research this subject. ' + 'q' * (MAX_QUESTION * 2) + instruction
        with patch('src.agents.visualizer.structured', return_value=Output(version=1, figures=[])) as model:
            self.assertEqual(generate(report, question=question)['status'], 'empty')
        payload = model.call_args.args[1]
        sampled = payload['report']
        self.assertEqual(len(sampled), MAX_INPUT)
        self.assertTrue(sampled.startswith('# Heading\n'))
        self.assertTrue(sampled.endswith('x' * 100))
        self.assertEqual(len(payload['question']), MAX_QUESTION)
        self.assertTrue(payload['question'].startswith('Research this subject. '))
        self.assertTrue(payload['question'].endswith(instruction))

    def test_resolve_report_headings_and_keep_valid_unplaced_figures(self):
        report = '# Title\n\n## First\n\n## Shared\n\n## Shared\n\n## References'
        base = {'kind': 'timeline', 'title': 'History', 'summary': 'Events',
                'data': {'scale': 'sequence', 'events': [{'id': 'a', 'label': 'First'}]}}
        placements = [
            ({'section_title': 'First', 'section_line': 2}, 3),
            ({'section_title': 'Shared', 'section_line': 7}, 7),
            ({'section_title': 'Shared'}, None),
            ({'section_title': 'Unknown', 'section_line': 3}, None),
            ({'section_line': 3}, 3),
            ({'section_line': 9}, None),
            ({'section_line': True}, None),
        ]
        figures = [dict(base, id=str(i), **placement) for i, (placement, _) in enumerate(placements)]
        with patch('src.agents.visualizer.structured', return_value=Output(version=1, figures=figures)) as model:
            result = generate(report)
        self.assertEqual(result['status'], 'ready')
        self.assertEqual([f.get('section_line') for f in result['figures']], [line for _, line in placements])
        self.assertTrue(all('section_title' not in f for f in result['figures']))
        model.assert_called_once()

    def test_rejected_figure_logs_schema_path_without_model_values(self):
        base = {'id': 't', 'kind': 'timeline', 'title': 'History', 'summary': 'Events',
                'data': {'scale': 'sequence', 'events': [{'id': 'a', 'label': 'Event'}]}}
        bad = copy.deepcopy(base)
        bad['section_line'] = 999
        bad['data']['events'][0] = {'id': 'a', 'private-key': 'private-value'}
        with patch('src.agents.visualizer.structured', return_value=Output(version=1, figures=[bad, base])), \
             self.assertLogs('tufa.agent.visualizer', level='INFO') as logs:
            result = generate('# Title')
        self.assertEqual(result['figures'], [base])
        output = '\n'.join(logs.output)
        self.assertIn('code=anchor path=figures[0].section_line', output)
        self.assertIn('code=missing_field path=figures[0].data.events[0].label', output)
        self.assertNotIn('private', output)

    def test_category_axis_uses_label_and_scatter_requires_numeric_coordinates(self):
        from src.agents.visualizer import validate_figure

        for mode, x, accepted in [('bar', 'Group A', True), ('line', None, True),
                                  ('bar', 'Group B', False), ('scatter', 'Group A', False),
                                  ('scatter', 1.25, True)]:
            point = {'id': 'sample', 'label': 'Group A', 'x': x, 'y': 2}
            figure = {'id': 'plot', 'kind': 'chart', 'title': 'Plot', 'summary': 'Summary',
                      'data': {'mode': mode, 'x_label': 'Group', 'y_label': 'Value',
                               'series': [{'id': 'series', 'label': 'Series', 'points': [point]}]}}
            with self.subTest(mode=mode, x=x):
                if accepted:
                    validate_figure(figure, set())
                    self.assertEqual('x' in point, mode == 'scatter')
                else:
                    with self.assertRaises(ValueError):
                        validate_figure(figure, set())

    def test_retired_hotspot_canvas_is_rejected(self):
        retired = {
            'id': 'map', 'kind': 'hotspots', 'title': 'Map', 'summary': 'Locations',
            'data': {'shapes': [], 'spots': [{'id': 'a', 'label': 'A', 'x': 0.5, 'y': 0.5}]},
        }
        orbit = {
            'id': 'orbit', 'kind': 'orbit', 'title': 'Solar system', 'summary': 'Orbital order',
            'data': {
                'center': {'id': 'sun', 'label': 'Sun'},
                'rings': [{'id': 'inner'}],
                'objects': [{'id': 'earth', 'label': 'Earth', 'ring': 'inner'}],
            },
        }
        for figures, status, expected in [([retired], 'failed', []), ([retired, orbit], 'ready', [orbit])]:
            with self.subTest(status=status), patch(
                'src.agents.visualizer.structured', return_value=Output(version=1, figures=figures)
            ):
                result = generate('# Solar system\nEarth orbits the Sun.')
                self.assertEqual(result['status'], status)
                self.assertEqual(result['figures'], expected)

    def test_relationships_and_numeric_bounds(self):
        from src.agents.visualizer import validate_figure

        figure = {'id':'flow', 'kind':'flow', 'title':'Flow', 'summary':'Steps', 'data':{
            'nodes':[{'id':'a','label':'A'}, {'id':'b','label':'B'}],
            'edges':[{'id':'ab','source':'a','target':'b','label':'Next'},
                     {'id':'ba','source':'b','target':'a','label':'Return','back':True}]}}
        self.assertEqual(validate_figure(figure, set()), figure)
        figure['data']['edges'][1]['back'] = False
        with self.assertRaises(ValueError):
            validate_figure(figure, set())
        figure['data']['edges'][1]['back'] = True
        figure['data']['nodes'][0]['detail'] = 'https://example.org/unsafe'
        with self.assertRaises(ValueError):
            validate_figure(figure, set())
        chart = {'id':'chart','kind':'chart','title':'Values','summary':'Comparison','data':{
            'mode':'bar','x_label':'Group','y_label':'Rate','series':[{'id':'s','label':'Series',
            'points':[{'id':'p','label':'A','y':None}, {'id':'q','label':'B','y':2,'low':1,'high':3}]}]}}
        self.assertEqual(validate_figure(chart, set()), chart)
        chart['data']['series'][0]['points'][1]['high'] = 1
        with self.assertRaises(ValueError):
            validate_figure(chart, set())

    def test_worker_delivery_and_retry_are_isolated(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'TUFA_DATA_DIR':directory}):
            initialize_storage()
            project = repo.create_project('test')['id']
            user_question = 'Place one diagram in each of the first three sections.'
            question = repo.create_question(project, None, user_question, 'local', reasoning_effort='high')
            run_id = question['run_id']
            report = '# Section\n' + 'report ' * 30
            before_publish = []
            def agent(research, *, history, on_stage, on_subtask, on_event, on_detail):
                on_event('node.completed', {'node':'reporter'})
                return report, []
            def failing(*args, **kwargs):
                task = repo.get_task(run_id)
                before_publish.append((task['stage'], task['result']))
                raise RuntimeError('fixture')
            with patch('src.agents.literature.run', side_effect=agent), patch('src.agents.visualizer.generate', side_effect=failing) as initial:
                self.assertTrue(run_once())
            self.assertEqual(before_publish, [('visualizer', None)])
            self.assertEqual(initial.call_args.args[0], report)
            self.assertEqual(initial.call_args.args[1]['reasoning_effort'], 'high')
            self.assertEqual(initial.call_args.kwargs['question'], user_question)
            task = repo.get_task(run_id); rid = task['result']['report_id']
            self.assertEqual(task['status'], 'succeeded')
            self.assertEqual(repo.get_report(rid)['content'], report)
            self.assertEqual(report_visualization(rid)['status'], 'failed')
            self.assertEqual(retry_report_visualization(rid)['status'], 'pending')
            self.assertEqual(retry_report_visualization(rid)['status'], 'pending')
            ready = {'version':1,'status':'ready','figures':[{'id':'a'}]}
            with patch('src.agents.visualizer.generate', return_value=ready) as regenerate:
                self.assertTrue(run_once())
            self.assertEqual(regenerate.call_args.args[0], report)
            self.assertEqual(regenerate.call_args.args[1]['reasoning_effort'], 'high')
            self.assertEqual(regenerate.call_args.kwargs['question'], user_question)
            self.assertEqual(report_visualization(rid), ready)
            self.assertEqual(repo.get_report(rid)['content'], report)
            with self.assertRaises(HTTPException) as error:
                retry_report_visualization(rid)
            self.assertEqual(error.exception.status_code, 409)
            self.assertEqual(repo.delete_conversation(question['conversation_id']), 'deleted')
            with self.assertRaises(HTTPException) as error:
                report_visualization(rid)
            self.assertEqual(error.exception.status_code, 404)
