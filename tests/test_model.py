import json
import os
import tempfile
import unittest
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
from jinja2 import StrictUndefined, UndefinedError
from pydantic import BaseModel, ConfigDict

from src.agents.literature import ResearchActionOutput
from src.agents.visualizer import Output as VisualizationOutput
import src.integrations.model as model_client
from src.integrations.model import PROMPT_ENV, PROMPT_IDS, ModelServiceError, StructuredOutputError, structured, structured_input_units


class Output(BaseModel):
    answer: str


class ModelTests(unittest.TestCase):
    def setUp(self):
        model_client.UNSUPPORTED_REQUEST_PARAMS.clear()
        self.diagnostics = patch('src.integrations.model.record_failure', return_value='diagnostic-1')
        self.diagnostics_mock = self.diagnostics.start()
        self.addCleanup(self.diagnostics.stop)

    @staticmethod
    def context(role='test node', mode='none', tools=None, local_papers=None, research_mode='auto'):
        return {
            'node_role': role,
            'search_mode': mode,
            'research_mode': research_mode,
            'available_tools': tools or [],
            'local_papers': local_papers or [],
        }

    @staticmethod
    def response(content='{"answer":"ok"}', status=200, *, finish_reason=None):
        request = httpx.Request('POST', 'https://example.invalid/v1/chat/completions')
        if status != 200:
            return httpx.Response(status, request=request, text=content)
        return httpx.Response(200, request=request, json={'choices': [
            {'message': {'content': content}, 'finish_reason': finish_reason},
        ]})

    @staticmethod
    def native_tools():
        return [{
            'name': 'search_papers',
            'description': 'Search the current project papers.',
            'input_schema': {
                'type': 'object',
                'properties': {
                    'query': {'type': 'string'},
                    'reason': {'type': 'string', 'maxLength': 240},
                },
                'required': ['query'],
                'additionalProperties': False,
            },
        }]

    def test_all_real_prompt_ids_render_time_and_schema_at_http_boundary(self):
        cases = [
            ('runtime/dispatcher', '分流角色', 'none', []),
            ('literature/preprocesser', '分类角色', 'none', []),
            ('literature/background_investigator', '背景调查角色', 'none', [{'name': 'search_web', 'description': '网页检索', 'input_schema': {}}]),
            ('literature/planner', '计划角色', 'paper', [{'name': 'search_papers', 'description': '论文检索', 'input_schema': {}}]),
            ('literature/route', '路由角色', 'paper', []),
            ('literature/researcher', '论文研究角色', 'paper', [{'name': 'collect_evidence', 'description': '提取证据', 'input_schema': {}}]),
            ('literature/analyst', '分析角色', 'web', []),
            ('literature/reporter', '报告角色', 'web', []),
            ('literature/visualizer', 'visualizer', 'none', []),
        ]
        self.assertEqual({case[0] for case in cases}, PROMPT_IDS)
        self.assertIs(PROMPT_ENV.undefined, StrictUndefined)
        self.assertIs(PROMPT_ENV.autoescape, False)
        output = {'answer': 'ok'}
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        payload = {'question': '材料 {{ CURRENT_TIME }} {{ OUTPUT_SCHEMA }} {% include "private" %}'}
        clock_values = [
            datetime(2026, 12, 31, 23, 59, 51, tzinfo=timezone(timedelta(hours=8))) + timedelta(seconds=offset)
            for offset in range(len(cases))
        ]
        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.datetime') as clock:
            clock.now.side_effect = clock_values
            for index, (prompt_id, role, mode, tools) in enumerate(cases):
                expected_output = {'version': 1, 'figures': []} if prompt_id == 'literature/visualizer' else output
                schema = VisualizationOutput if prompt_id == 'literature/visualizer' else Output
                with self.subTest(prompt_id=prompt_id), patch('src.integrations.model.httpx.post', return_value=self.response(json.dumps(expected_output))) as post:
                    text_output = prompt_id in {'literature/planner', 'literature/route', 'literature/researcher', 'literature/analyst', 'literature/reporter'}
                    result = structured(prompt_id, payload, None if text_output else schema, template_context=self.context(role, mode, tools))
                self.assertEqual(json.loads(result) if text_output else result.model_dump(), expected_output)
                body = post.call_args.kwargs['json']
                system, user = body['messages']
                expected_time = clock_values[index].isoformat(timespec='seconds')
                if prompt_id != 'literature/visualizer':
                    self.assertTrue(system['content'].startswith(f'---\nCURRENT_TIME: {expected_time}\n---\n'))
                self.assertIn(role, system['content'])
                if prompt_id not in {'runtime/dispatcher', 'literature/route', 'literature/planner', 'literature/visualizer'}:
                    self.assertIn(f'`{mode}`', system['content'])
                for tool in tools:
                    self.assertNotIn(tool['name'], system['content'])
                    self.assertNotIn(tool['description'], system['content'])
                if not text_output:
                    self.assertIn(json.dumps(schema.model_json_schema(), ensure_ascii=False, separators=(',', ':')), system['content'])
                self.assertNotIn('{{ CURRENT_TIME }}', system['content'])
                self.assertNotIn('{{ OUTPUT_SCHEMA }}', system['content'])
                self.assertEqual(user['role'], 'user')
                self.assertEqual(json.loads(user['content']), payload)
                if text_output:
                    self.assertNotIn('response_format', body)
                else:
                    self.assertEqual(body['response_format'], {'type': 'json_object'})
        self.assertEqual(clock.now.call_count, len(cases))

    def test_visualizer_defaults_to_medium_and_honors_explicit_effort_within_its_budget(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        payload = {'question': 'Include three diagrams.', 'report': '# Report', 'headings': [{'line': 1, 'title': 'Report'}]}
        for effort, expected in [(None, 'medium'), ('high', 'high'), ('low', 'low')]:
            with self.subTest(effort=effort):
                with (
                    patch('src.integrations.model.settings.model_config', return_value=config),
                    patch('src.integrations.model.httpx.post', return_value=self.response('{"version":1,"figures":[]}')) as post,
                ):
                    structured('literature/visualizer', payload, VisualizationOutput,
                               model_options={'reasoning_effort': effort}, max_attempts=1)
                post.assert_called_once()
                self.assertEqual(post.call_args.kwargs['timeout'], 45)
                body = post.call_args.kwargs['json']
                self.assertEqual(body['max_completion_tokens'], 8192)
                self.assertEqual(body['reasoning_effort'], expected)
                self.assertEqual(json.loads(body['messages'][1]['content']), payload)

    def test_visualizer_retries_only_rejected_effort_and_keeps_its_cap(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        replies = iter([
            self.response('{"error":{"param":"reasoning_effort","message":"Unsupported value: medium"}}', status=400),
            self.response('{"version":1,"figures":[]}'),
            self.response('{"version":1,"figures":[]}'),
            self.response('{"error":{"param":"max_completion_tokens","code":"unsupported_parameter"}}', status=400),
        ])
        sent = []

        def reply(_url, *, headers, json, timeout):
            sent.append((json.get('reasoning_effort'), json['max_completion_tokens'], timeout))
            return next(replies)

        with (
            patch('src.integrations.model.settings.model_config', return_value=config),
            patch('src.integrations.model.httpx.post', side_effect=reply),
        ):
            for _ in range(2):
                result = structured('literature/visualizer', {}, VisualizationOutput, max_attempts=1)
                self.assertEqual(result.figures, [])
            with self.assertRaises(ModelServiceError):
                structured('literature/visualizer', {}, VisualizationOutput, model_options={'reasoning_effort': 'high'}, max_attempts=1)
        self.assertEqual(sent, [('medium', 8192, 45), (None, 8192, 45), (None, 8192, 45), ('high', 8192, 45)])

    def test_structured_input_units_measure_rendered_system_and_serialized_payload_deterministically(self):
        context = self.context('planner role', 'paper', [{'name': 'search_papers', 'description': 'search', 'input_schema': {}}])
        first_payload = {'question': '中文 {{ CURRENT_TIME }}', 'phase': 'query'}
        units = structured_input_units('literature/planner', first_payload, Output, template_context=context)
        self.assertIs(type(units), int)
        self.assertGreater(units, len(json.dumps(first_payload, ensure_ascii=False)))
        self.assertEqual(
            units,
            structured_input_units('literature/planner', first_payload, Output, template_context=context),
        )
        self.assertGreater(
            structured_input_units('literature/planner', {**first_payload, 'evidence': ['更多证据'] * 20}, Output, template_context=context),
            units,
        )

    def test_native_tools_are_included_in_research_input_estimate_without_injected_output_schema(self):
        tools = self.native_tools()
        context = self.context('researcher', 'paper', tools)
        payload = {'question': 'find evidence', 'phase': 'act'}
        native_without_tools_units = structured_input_units(
            'literature/researcher', payload, ResearchActionOutput,
            template_context=context, native_tools=[],
        )
        native_units = structured_input_units(
            'literature/researcher', payload, ResearchActionOutput,
            template_context=context, native_tools=tools,
        )
        self.assertGreater(native_units, native_without_tools_units)

        config = {'base_url': 'https://native-tools.example/v1', 'model': 'test'}
        response = httpx.Response(
            200,
            request=httpx.Request('POST', config['base_url'] + '/chat/completions'),
            json={'choices': [{'finish_reason': 'stop', 'message': {'content': 'done'}}]},
        )
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.post', return_value=response) as post:
            result = structured(
                'literature/researcher', payload, ResearchActionOutput,
                template_context=context, native_tools=tools,
            )

        self.assertEqual(result.action, 'finish')
        body = post.call_args.kwargs['json']
        self.assertNotIn('response_format', body)
        self.assertEqual(body['tool_choice'], 'auto')
        self.assertEqual(body['tools'], [{
            'type': 'function',
            'function': {
                'name': 'search_papers',
                'description': 'Search the current project papers.',
                'parameters': tools[0]['input_schema'],
            },
        }])
        system = body['messages'][0]['content']
        self.assertNotIn('OUTPUT_SCHEMA', system)
        self.assertNotIn('JSON Schema 为准', system)

    def test_native_tool_call_maps_reason_out_of_arguments(self):
        tools = self.native_tools()
        config = {'base_url': 'https://native-action.example/v1', 'model': 'test'}
        response = httpx.Response(
            200,
            request=httpx.Request('POST', config['base_url'] + '/chat/completions'),
            json={'choices': [{
                'finish_reason': 'tool_calls',
                'message': {
                    'content': None,
                    'tool_calls': [{
                        'id': 'call-1',
                        'type': 'function',
                        'function': {
                            'name': 'search_papers',
                            'arguments': json.dumps({
                                'query': 'causal inference',
                                'reason': 'Find primary literature for the current requirement.',
                            }),
                        },
                    }],
                },
            }]},
        )
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.post', return_value=response) as post:
            result = structured(
                'literature/researcher', {'phase': 'act'}, ResearchActionOutput,
                template_context=self.context('researcher', 'paper', tools), native_tools=tools,
            )

        self.assertEqual(result.action, 'tool')
        self.assertEqual(result.tool_name, 'search_papers')
        self.assertEqual(result.arguments, {'query': 'causal inference'})
        self.assertEqual(result.reason, 'Find primary literature for the current requirement.')
        self.assertNotIn('response_format', post.call_args.kwargs['json'])

    def test_native_tool_stream_assembles_fragments_by_index_and_hides_internal_deltas(self):
        tools = [
            *self.native_tools(),
            {
                'name': 'read_paper',
                'description': 'Read a selected paper.',
                'input_schema': {'type': 'object', 'properties': {'paper_id': {'type': 'string'}}},
            },
        ]
        request = httpx.Request('POST', 'https://native-stream.example/v1/chat/completions')
        events = [
            {'choices': [{'delta': {
                'reasoning_content': 'private reasoning',
                'content': 'private assistant text',
                'tool_calls': [
                    {'index': 1, 'id': 'call-later', 'type': 'function', 'function': {'name': 'not_registered', 'arguments': '{incomplete'}},
                    {'index': 0, 'id': 'call-first', 'type': 'function', 'function': {'name': 'search_', 'arguments': '{"query":"causal'}},
                ],
            }}]},
            {'choices': [{'delta': {
                'tool_calls': [
                    {'index': 0, 'function': {'name': 'papers', 'arguments': ' inference","reason":"Need primary support."}'}},
                ],
            }}]},
            {'choices': [{'delta': {}, 'finish_reason': 'tool_calls'}],
             'usage': {'prompt_tokens': 25, 'completion_tokens': 12, 'total_tokens': 37}},
        ]
        payload = ''.join('data: ' + json.dumps(event) + '\n\n' for event in events) + 'data: [DONE]\n\n'
        response = httpx.Response(200, request=request, headers={'content-type': 'text/event-stream'}, content=payload)
        observed = []
        config = {'base_url': 'https://native-stream.example/v1', 'model': 'test'}
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.stream', return_value=nullcontext(response)) as stream:
            result = structured(
                'literature/researcher', {'phase': 'act'}, ResearchActionOutput,
                template_context=self.context('researcher', 'paper', tools), native_tools=tools,
                on_stream=lambda kind, data: observed.append((kind, data)),
            )

        self.assertEqual((result.tool_name, result.arguments['query']), ('search_papers', 'causal inference'))
        self.assertEqual(result.reason, 'Need primary support.')
        self.assertEqual([kind for kind, _ in observed], ['model.started', 'model.completed'])
        self.assertNotIn('private reasoning', json.dumps(observed))
        self.assertNotIn('causal inference', json.dumps(observed))
        body = stream.call_args.kwargs['json']
        self.assertTrue(body['stream'])
        self.assertNotIn('response_format', body)
        self.assertEqual(body['tool_choice'], 'auto')

    def test_native_no_call_ignores_content_and_malformed_or_unknown_calls_fail_safely(self):
        tools = self.native_tools()
        config = {'base_url': 'https://native-invalid.example/v1', 'model': 'test'}
        no_call = httpx.Response(
            200,
            request=httpx.Request('POST', config['base_url'] + '/chat/completions'),
            json={'choices': [{'finish_reason': 'stop', 'message': {
                'content': '{"action":"tool","tool_name":"search_papers","arguments":{"query":"must not run"}}',
            }}]},
        )
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.post', return_value=no_call):
            result = structured(
                'literature/researcher', {'phase': 'act'}, ResearchActionOutput,
                template_context=self.context('researcher', 'paper', tools), native_tools=tools,
            )
        self.assertEqual(result.action, 'finish')

        invalid_calls = [
            [{'type': 'function', 'function': {'name': 'search_papers', 'arguments': '{"query":'}}],
            [{'type': 'function', 'function': {'name': 'search_papers', 'arguments': '{"query":"ok",}'}}],
            [{'type': 'function', 'function': {'name': 'search_papers', 'arguments': '{"query":"first","query":"second"}'}}],
            [{'type': 'function', 'function': {'name': 'search_papers'}}],
            [{'type': 'function', 'function': {'name': 'not_registered', 'arguments': '{}'}}],
            [{'type': 'function', 'function': {'name': 'search_papers', 'arguments': '[]'}}],
        ]
        for calls in invalid_calls:
            with self.subTest(calls=calls), \
                 patch('src.integrations.model.settings.model_config', return_value=config), \
                 patch('src.integrations.model.httpx.post', return_value=httpx.Response(
                     200,
                     request=httpx.Request('POST', config['base_url'] + '/chat/completions'),
                     json={'choices': [{'finish_reason': 'tool_calls', 'message': {'tool_calls': calls}}]},
                 )) as post:
                with self.assertRaises(StructuredOutputError):
                    structured(
                        'literature/researcher', {'phase': 'act'}, ResearchActionOutput,
                        template_context=self.context('researcher', 'paper', tools), native_tools=tools,
                    )
            self.assertEqual(post.call_count, 1)
            self.assertIsNone(self.diagnostics_mock.call_args.kwargs['response'])

        content_filtered = httpx.Response(
            200,
            request=httpx.Request('POST', config['base_url'] + '/chat/completions'),
            json={'choices': [{'finish_reason': 'content_filter', 'message': {'content': ''}}]},
        )
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.post', return_value=content_filtered) as post:
            with self.assertRaises(StructuredOutputError):
                structured(
                    'literature/researcher', {'phase': 'act'}, ResearchActionOutput,
                    template_context=self.context('researcher', 'paper', tools), native_tools=tools,
                )
        self.assertEqual(post.call_count, 1)

        request = httpx.Request('POST', config['base_url'] + '/chat/completions')
        incomplete = ''.join('data: ' + json.dumps(event) + '\n\n' for event in [
            {'choices': [{'delta': {'tool_calls': [{
                'index': 0,
                'type': 'function',
                'function': {'name': 'search_papers', 'arguments': '{"query":'},
            }]}}]},
            {'choices': [{'delta': {}, 'finish_reason': 'tool_calls'}]},
        ]) + 'data: [DONE]\n\n'
        response = httpx.Response(200, request=request, headers={'content-type': 'text/event-stream'}, content=incomplete)
        observed = []
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.stream', return_value=nullcontext(response)) as stream:
            with self.assertRaises(StructuredOutputError):
                structured(
                    'literature/researcher', {'phase': 'act'}, ResearchActionOutput,
                    template_context=self.context('researcher', 'paper', tools), native_tools=tools,
                    on_stream=lambda kind, data: observed.append((kind, data)),
                )
        self.assertEqual(stream.call_count, 1)
        self.assertEqual([kind for kind, _ in observed], ['model.started', 'model.failed'])
        self.assertNotIn('query', json.dumps(observed))

        unmarked = ''.join('data: ' + json.dumps(event) + '\n\n' for event in [
            {'choices': [{'delta': {'tool_calls': [{
                'index': 0,
                'type': 'function',
                'function': {'name': 'search_papers', 'arguments': '{"query":"complete"}'},
            }]}}]},
        ])
        response = httpx.Response(200, request=request, headers={'content-type': 'text/event-stream'}, content=unmarked)
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.stream', return_value=nullcontext(response)) as stream:
            with self.assertRaises(StructuredOutputError):
                structured(
                    'literature/researcher', {'phase': 'act'}, ResearchActionOutput,
                    template_context=self.context('researcher', 'paper', tools), native_tools=tools,
                    on_stream=lambda *_: None,
                )
        self.assertEqual(stream.call_count, 1)

    def test_native_tool_400_is_not_retried_as_an_optional_parameter_fallback(self):
        tools = self.native_tools()
        config = {'base_url': 'https://native-400.example/v1', 'model': 'test'}
        rejected = httpx.Response(
            400,
            request=httpx.Request('POST', config['base_url'] + '/chat/completions'),
            json={'error': {'message': 'Unsupported parameter: tools', 'param': 'tools'}},
        )
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.post', return_value=rejected) as post:
            with self.assertRaisesRegex(ModelServiceError, r'HTTP 400'):
                structured(
                    'literature/researcher', {'phase': 'act'}, ResearchActionOutput,
                    template_context=self.context('researcher', 'paper', tools), native_tools=tools,
                )
        self.assertEqual(post.call_count, 1)
        self.assertIn('tools', post.call_args.kwargs['json'])
        self.assertEqual(post.call_args.kwargs['json']['tool_choice'], 'auto')

    def test_decision_stages_use_role_specific_output_caps_and_writing_stages_are_uncapped(self):
        config = {'base_url': 'https://decision-options.example/v1', 'model': 'test'}
        with patch('src.integrations.model.settings.model_config', return_value=config):
            for prompt_id, payload, cap in (
                ('literature/background_investigator', {'phase': 'query'}, 8192),
                ('literature/planner', {}, 8192),
                ('literature/analyst', {}, 8192),
                ('literature/route', {}, 4096),
                ('literature/researcher', {'phase': 'act'}, 4096),
            ):
                with self.subTest(prompt_id=prompt_id), patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
                    structured(prompt_id, payload, Output, template_context=self.context())
                request = post.call_args.kwargs['json']
                self.assertEqual(request['reasoning_effort'], 'low')
                self.assertEqual(request['max_completion_tokens'], cap)

            for prompt_id, payload in (
                ('runtime/dispatcher', {'phase': 'query'}),
                ('literature/researcher', {'phase': 'draft'}),
                ('literature/reporter', {}),
            ):
                with self.subTest(prompt_id=prompt_id), patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
                    structured(prompt_id, payload, Output, template_context=self.context())
                request = post.call_args.kwargs['json']
                self.assertNotIn('reasoning_effort', request)
                self.assertNotIn('max_completion_tokens', request)

    def test_deep_automatic_efforts_are_role_specific_and_uncapped_above_low(self):
        config = {'base_url': 'https://deep-effort.example/v1', 'model': 'test'}
        cases = (
            ('literature/background_investigator', {'phase': 'query'}, 'medium'),
            ('literature/planner', {}, 'high'),
            ('literature/researcher', {'phase': 'act'}, 'medium'),
            ('literature/researcher', {'phase': 'draft'}, 'high'),
            ('literature/analyst', {}, 'high'),
            ('literature/reporter', {}, 'high'),
        )
        with patch('src.integrations.model.settings.model_config', return_value=config):
            for prompt_id, payload, expected_effort in cases:
                with self.subTest(prompt_id=prompt_id, phase=payload.get('phase')), \
                     patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
                    structured(
                        prompt_id, payload, Output,
                        model_options={'research_depth': 'deep'},
                        template_context=self.context(),
                    )
                request = post.call_args.kwargs['json']
                self.assertEqual(request['reasoning_effort'], expected_effort)
                self.assertNotIn('max_completion_tokens', request)

            for prompt_id, payload in (
                ('runtime/dispatcher', {'phase': 'query'}),
            ):
                with self.subTest(prompt_id=prompt_id), \
                     patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
                    structured(
                        prompt_id, payload, Output,
                        model_options={'research_depth': 'deep'},
                        template_context=self.context(),
                    )
                request = post.call_args.kwargs['json']
                self.assertNotIn('reasoning_effort', request)
                self.assertNotIn('max_completion_tokens', request)

    def test_depth_profile_preserves_light_and_standard_default_decisions(self):
        config = {'base_url': 'https://default-depth.example/v1', 'model': 'test'}
        cases = (
            ('light', 'literature/background_investigator', {'phase': 'query'}),
            ('standard', 'literature/planner', {}),
            ('light', 'literature/analyst', {}),
            ('standard', 'literature/researcher', {'phase': 'act'}),
        )
        with patch('src.integrations.model.settings.model_config', return_value=config):
            for depth, prompt_id, payload in cases:
                with self.subTest(depth=depth, prompt_id=prompt_id), \
                     patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
                    structured(
                        prompt_id, payload, Output,
                        model_options={'research_depth': depth},
                        template_context=self.context(),
                    )
                request = post.call_args.kwargs['json']
                self.assertEqual(request['reasoning_effort'], 'low')
                self.assertEqual(request['max_completion_tokens'], 4096 if prompt_id == 'literature/researcher' else 8192)

    def test_explicit_effort_overrides_default_and_higher_effort_has_no_output_cap(self):
        config = {'base_url': 'https://explicit-effort.example/v1', 'model': 'test'}
        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
            structured('literature/planner', {}, Output,
                       model_options={'research_depth': 'deep', 'reasoning_effort': 'medium'}, template_context=self.context())
        request = post.call_args.kwargs['json']
        self.assertEqual(request['reasoning_effort'], 'medium')
        self.assertNotIn('max_completion_tokens', request)

    def test_explicit_low_overrides_deep_automatic_effort_and_keeps_decision_cap(self):
        config = {'base_url': 'https://explicit-low-deep.example/v1', 'model': 'test'}
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
            structured(
                'literature/planner', {}, Output,
                model_options={'research_depth': 'deep', 'reasoning_effort': 'low'},
                template_context=self.context(),
            )
        request = post.call_args.kwargs['json']
        self.assertEqual(request['reasoning_effort'], 'low')
        self.assertEqual(request['max_completion_tokens'], 8192)

    def test_optional_decision_parameters_retry_only_after_explicit_rejection_and_cache_support(self):
        config = {'base_url': 'https://option-compat.example/v1', 'model': 'test'}
        request = httpx.Request('POST', config['base_url'] + '/chat/completions')
        rejected = httpx.Response(
            400,
            request=request,
            json={'error': {'message': 'Unsupported parameter: max_completion_tokens', 'param': 'max_completion_tokens'}},
        )
        sent = []

        def post(url, **kwargs):
            sent.append(dict(kwargs['json']))
            return rejected if len(sent) == 1 else self.response()

        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.httpx.post', side_effect=post):
            structured('literature/planner', {}, Output, template_context=self.context())
            structured('literature/planner', {}, Output, template_context=self.context())

        self.assertEqual(len(sent), 3)
        self.assertEqual(sent[0]['max_completion_tokens'], 8192)
        self.assertNotIn('max_completion_tokens', sent[1])
        self.assertNotIn('max_completion_tokens', sent[2])
        self.assertTrue(all(request['reasoning_effort'] == 'low' for request in sent))
        self.assertLessEqual(len(model_client.UNSUPPORTED_REQUEST_PARAMS), model_client.MAX_UNSUPPORTED_REQUEST_PARAMS)

    def test_explicit_unsupported_user_effort_retries_without_only_that_option(self):
        config = {'base_url': 'https://explicit-unsupported.example/v1', 'model': 'test'}
        request = httpx.Request('POST', config['base_url'] + '/chat/completions')
        rejected = httpx.Response(
            400,
            request=request,
            json={'error': {'message': 'Unsupported parameter: reasoning_effort', 'param': 'reasoning_effort'}},
        )
        sent = []

        def post(url, **kwargs):
            sent.append(dict(kwargs['json']))
            return rejected if len(sent) == 1 else self.response()

        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.post', side_effect=post):
            result = structured(
                'literature/planner', {}, Output,
                model_options={'reasoning_effort': 'high'},
                template_context=self.context(),
            )
        self.assertEqual(result.answer, 'ok')
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0]['reasoning_effort'], 'high')
        self.assertNotIn('max_completion_tokens', sent[0])
        self.assertNotIn('reasoning_effort', sent[1])
        self.assertNotIn('max_completion_tokens', sent[1])
        self.assertTrue(model_client._parameter_is_known_unsupported(config, 'reasoning_effort'))

    def test_rejected_explicit_effort_value_is_cached_without_disabling_other_levels(self):
        config = {'base_url': 'https://specific-effort.example/v1', 'model': 'test'}
        request = httpx.Request('POST', config['base_url'] + '/chat/completions')
        rejected = httpx.Response(
            400,
            request=request,
            json={'error': {'message': 'Invalid value for reasoning_effort: high is not supported', 'param': 'reasoning_effort'}},
        )
        sent = []

        def post(url, **kwargs):
            sent.append(dict(kwargs['json']))
            return rejected if len(sent) == 1 else self.response()

        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.post', side_effect=post):
            for effort in ('high', 'medium', 'high'):
                structured(
                    'literature/planner', {}, Output,
                    model_options={'reasoning_effort': effort},
                    template_context=self.context(),
                )

        self.assertEqual(len(sent), 4)
        self.assertEqual(sent[0]['reasoning_effort'], 'high')
        self.assertNotIn('reasoning_effort', sent[1])
        self.assertEqual(sent[2]['reasoning_effort'], 'medium')
        self.assertNotIn('reasoning_effort', sent[3])
        self.assertTrue(model_client._parameter_is_known_unsupported(config, 'reasoning_effort=high'))
        self.assertFalse(model_client._parameter_is_known_unsupported(config, 'reasoning_effort=medium'))
        self.assertFalse(model_client._parameter_is_known_unsupported(config, 'reasoning_effort'))

    def test_invalid_parameter_value_does_not_trigger_compatibility_retry(self):
        config = {'base_url': 'https://invalid-value.example/v1', 'model': 'test'}
        request = httpx.Request('POST', config['base_url'] + '/chat/completions')
        rejected = httpx.Response(
            400,
            request=request,
            json={'error': {'message': 'Invalid value for max_completion_tokens', 'param': 'max_completion_tokens'}},
        )
        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.httpx.post', return_value=rejected) as post:
            with self.assertRaises(ModelServiceError):
                structured('literature/planner', {}, Output, template_context=self.context())
        self.assertEqual(post.call_count, 1)

    def test_sse_reasoning_budget_conflict_drops_only_cap_and_remembers_pair(self):
        config = {'base_url': 'https://reasoning-budget.example/v1', 'model': 'qwen3.7-flash'}
        request = httpx.Request('POST', config['base_url'] + '/chat/completions')
        rejected = httpx.Response(
            400,
            request=request,
            headers={'content-type': 'text/event-stream'},
            content=(
                'data: {"error":{"code":"invalid_parameter_error","param":null,'
                '"message":"max_completion_tokens [8192] must be greater than '
                'thinking_budget [10000]","type":"invalid_request_error"},"id":"evt-1"}\n\n'
            ),
        )

        def sse_response(content):
            encoded = (
                'data: ' + json.dumps({'choices': [{'delta': {'content': content}}]})
                + '\n\ndata: [DONE]\n\n'
            )
            return httpx.Response(
                200, request=request, headers={'content-type': 'text/event-stream'}, content=encoded,
            )

        # The first successful fallback response fails schema validation. Its
        # correction attempt must keep the dropped cap, as must the next call.
        responses = [rejected, sse_response('{}'), sse_response('{"answer":"ok"}'), sse_response('{"answer":"ok"}')]
        sent = []

        def stream(method, url, **kwargs):
            sent.append(dict(kwargs['json']))
            return nullcontext(responses.pop(0))

        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.stream', side_effect=stream), \
             self.assertLogs('src.integrations.model', level='INFO') as logs:
            first = structured(
                'literature/planner', {}, Output,
                model_options={'reasoning_effort': 'low'}, template_context=self.context(),
                on_stream=lambda *_: None,
            )
            second = structured(
                'literature/planner', {}, Output,
                model_options={'reasoning_effort': 'low'}, template_context=self.context(),
                on_stream=lambda *_: None,
            )

        self.assertEqual((first.answer, second.answer), ('ok', 'ok'))
        self.assertEqual(len(sent), 4)
        self.assertEqual(sent[0]['max_completion_tokens'], 8192)
        self.assertEqual(sent[0]['reasoning_effort'], 'low')
        for request_body in sent[1:]:
            self.assertNotIn('max_completion_tokens', request_body)
            self.assertEqual(request_body['reasoning_effort'], 'low')
        pair = 'reasoning_effort=low+max_completion_tokens=8192'
        self.assertTrue(model_client._parameter_is_known_unsupported(config, pair))
        self.assertFalse(model_client._parameter_is_known_unsupported({**config, 'model': 'other'}, pair))
        fallback_logs = [line for line in logs.output if 'model_option_fallback' in line]
        self.assertEqual(len(fallback_logs), 1)
        self.assertIn('option=max_completion_tokens', fallback_logs[0])
        self.assertIn('reason=reasoning_budget_conflict', fallback_logs[0])
        self.assertIn('status=400', fallback_logs[0])
        self.assertNotIn('thinking_budget', '\n'.join(logs.output))

    def test_generic_sse_http_400_does_not_trigger_parameter_retry(self):
        config = {'base_url': 'https://generic-sse-error.example/v1', 'model': 'test'}
        request = httpx.Request('POST', config['base_url'] + '/chat/completions')
        rejected = httpx.Response(
            400,
            request=request,
            headers={'content-type': 'text/event-stream'},
            content='data: {"error":{"message":"Bad request","type":"invalid_request_error"}}\n\n',
        )
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.stream', return_value=nullcontext(rejected)) as stream:
            with self.assertRaises(ModelServiceError):
                structured('literature/planner', {}, Output, template_context=self.context(), on_stream=lambda *_: None)
        self.assertEqual(stream.call_count, 1)
        sent = stream.call_args.kwargs['json']
        self.assertEqual(sent['reasoning_effort'], 'low')
        self.assertEqual(sent['max_completion_tokens'], 8192)
        self.assertEqual(len(model_client.UNSUPPORTED_REQUEST_PARAMS), 0)

    def test_rejected_default_effort_value_falls_back_without_disabling_other_effort_levels(self):
        config = {'base_url': 'https://effort-value.example/v1', 'model': 'test'}
        request = httpx.Request('POST', config['base_url'] + '/chat/completions')
        rejected = httpx.Response(
            400,
            request=request,
            json={'error': {'message': 'Invalid value for reasoning_effort: low is not supported', 'param': 'reasoning_effort'}},
        )
        sent = []

        def post(url, **kwargs):
            sent.append(dict(kwargs['json']))
            return rejected if len(sent) == 1 else self.response()

        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.httpx.post', side_effect=post):
            structured('literature/planner', {}, Output, template_context=self.context())
            structured('literature/planner', {}, Output, template_context=self.context())
            structured('literature/planner', {}, Output,
                       model_options={'reasoning_effort': 'high'}, template_context=self.context())

        self.assertEqual(len(sent), 4)
        self.assertEqual(sent[0]['reasoning_effort'], 'low')
        self.assertNotIn('reasoning_effort', sent[1])
        self.assertNotIn('reasoning_effort', sent[2])
        self.assertEqual(sent[3]['reasoning_effort'], 'high')
        self.assertTrue(model_client._parameter_is_known_unsupported(config, 'reasoning_effort=low'))
        self.assertFalse(model_client._parameter_is_known_unsupported(config, 'reasoning_effort'))

    def test_output_cap_length_response_is_recorded_without_same_cap_retry_for_json_and_stream(self):
        config = {'base_url': 'https://cap-length.example/v1', 'model': 'test'}
        request = httpx.Request('POST', config['base_url'] + '/chat/completions')
        usage = {'prompt_tokens': 100, 'completion_tokens': 4096, 'total_tokens': 4196}
        ordinary = httpx.Response(
            200,
            request=request,
            json={'choices': [{'message': {'content': '{"answer":"partial'}, 'finish_reason': 'length'}], 'usage': usage},
        )
        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.httpx.post', return_value=ordinary) as post, self.assertLogs('src.integrations.model', level='INFO') as logs:
            with self.assertRaises(StructuredOutputError):
                structured('literature/planner', {}, Output, template_context=self.context())
        self.assertEqual(post.call_count, 1)
        self.assertEqual(self.diagnostics_mock.call_args.kwargs['response'], '{"answer":"partial')
        self.assertEqual('\n'.join(logs.output).count('completion_tokens=4096'), 1)

        events = [
            {'choices': [{'delta': {'content': '{'}}]},
            {'choices': [{'delta': {}, 'finish_reason': 'length'}], 'usage': usage},
        ]
        encoded = ''.join('data: ' + json.dumps(event) + '\n\n' for event in events) + 'data: [DONE]\n\n'
        streamed = httpx.Response(200, request=request, headers={'content-type': 'text/event-stream'}, content=encoded)
        observed = []
        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.httpx.stream', return_value=nullcontext(streamed)) as stream:
            with self.assertRaises(StructuredOutputError):
                structured('literature/planner', {}, Output, template_context=self.context(),
                           on_stream=lambda kind, data: observed.append((kind, data)))
        self.assertEqual(stream.call_count, 1)
        self.assertEqual([kind for kind, _ in observed], ['model.started', 'model.delta', 'model.failed'])

    def test_repairs_delimiters_and_publishes_the_validated_preview_without_retry(self):
        events = []
        malformed = '{"answer":"证据中含 \\"引号\\"",}}'
        with patch('src.integrations.model.settings.model_config', return_value={'base_url': 'https://repair.example/v1', 'model': 'test'}), \
             patch('src.integrations.model.httpx.stream', return_value=nullcontext(
                 self.response(malformed, finish_reason='stop'),
             )) as stream, self.assertLogs('src.integrations.model', 'INFO') as logs:
            result = structured('runtime/dispatcher', {}, Output,
                                on_stream=lambda kind, data: events.append((kind, data)))
        self.assertEqual(result.answer, '证据中含 "引号"')
        stream.assert_called_once()
        self.diagnostics_mock.assert_not_called()
        self.assertFalse(any(kind == 'model.failed' for kind, _ in events))
        self.assertEqual(json.loads(events[-1][1]['text']), {'answer': result.answer})
        self.assertIn('model_call repaired', '\n'.join(logs.output))
        self.assertNotIn(result.answer, '\n'.join(logs.output))

    def test_retries_without_accepting_missing_wrong_type_duplicate_or_truncated_values(self):
        config = {'base_url': 'https://strict-repair.example/v1', 'model': 'test'}
        for content, reason, repair_called in (
            ('{}', 'stop', False),
            ('{"answer":["unexpected"]}', 'stop', False),
            ('{"answer":,"other":"value"}', 'stop', True),
            ('{"answer":"first","answer":"second",}', 'stop', True),
            ('{"answer":"first","answer":"second"}', 'stop', False),
            ('{"answer":"truncated"', 'stop', False),
            ('{"answer":"otherwise repairable",}', 'length', False),
            ('{"answer":"otherwise repairable",}', None, False),
        ):
            with self.subTest(content=content, reason=reason), \
                 patch('src.integrations.model.settings.model_config', return_value=config), \
                 patch('src.integrations.model.repair_json', wraps=model_client.repair_json) as repair, \
                 patch('src.integrations.model.httpx.post', side_effect=[
                     self.response(content, finish_reason=reason), self.response(),
                 ]) as post:
                result = structured('runtime/dispatcher', {}, Output)
            self.assertEqual(result.answer, 'ok')
            self.assertEqual(post.call_count, 2)
            self.assertEqual(repair.called, repair_called)

    def test_valid_json_is_accepted_even_when_provider_marks_length_finish_reason(self):
        config = {'base_url': 'https://valid-length.example/v1', 'model': 'test'}
        response = httpx.Response(
            200,
            request=httpx.Request('POST', config['base_url'] + '/chat/completions'),
            json={'choices': [{'message': {'content': '{"answer":"ok"}'}, 'finish_reason': 'length'}]},
        )
        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.httpx.post', return_value=response) as post:
            result = structured('literature/planner', {}, Output, template_context=self.context())
        self.assertEqual(result.answer, 'ok')
        self.assertEqual(post.call_count, 1)

    def test_reporter_returns_markdown_without_json_mode(self):
        config = {'base_url': 'https://report-repair.example/v1', 'model': 'test'}
        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.httpx.post', return_value=self.response('# 研究\n\n结论 [[E1]]')) as post:
            result = structured('literature/reporter', {'evidence': [{'id': 'E1'}]}, None, template_context=self.context())
        self.assertEqual(result, '# 研究\n\n结论 [[E1]]')
        self.assertNotIn('response_format', post.call_args.kwargs['json'])

    def test_streamed_reporter_recovers_from_initial_503(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        unavailable = self.response(status=503)
        unavailable.headers['Retry-After'] = '3'
        chunks = 'data: {"choices":[{"delta":{"content":"Recovered"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        ok = httpx.Response(200, request=unavailable.request, text=chunks, headers={'content-type': 'text/event-stream'})
        events = []
        with patch.object(model_client.settings, 'model_config', return_value=config), \
             patch.object(model_client.httpx, 'stream', side_effect=[nullcontext(unavailable), nullcontext(ok)]) as stream, \
             patch.object(model_client.time, 'sleep') as sleep:
            result = structured('literature/reporter', {}, None, on_stream=lambda kind, data: events.append((kind, data)))
        self.assertEqual(result, 'Recovered')
        self.assertEqual(stream.call_count, 2)
        sleep.assert_called_once_with(3)
        self.assertEqual([d['attempt'] for k, d in events if k == 'model.started'], [1, 2])

    def test_reporter_limits_retry_to_short_pre_response_503(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        for hint, expected_calls in [(None, 2), ('120', 1), ('bad', 1)]:
            response = self.response(status=503)
            if hint:
                response.headers['Retry-After'] = hint
            with self.subTest(hint=hint), patch.object(model_client.settings, 'model_config', return_value=config), \
                 patch.object(model_client.httpx, 'post', return_value=response) as post, \
                 patch.object(model_client.time, 'sleep') as sleep:
                with self.assertRaises(ModelServiceError):
                    structured('literature/reporter', {}, None)
                self.assertEqual(post.call_count, expected_calls)
                self.assertEqual(sleep.call_count, expected_calls - 1)

    def test_explainer_guidance_applies_to_direct_answers_and_reports(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        explainer = {**self.context(), 'report_format': 'explainer'}
        payload = {'question': '比较两种方法', 'outstanding_gaps': ['缺少直接实验']}
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
            structured('runtime/dispatcher', payload, Output, template_context=explainer)
            structured('literature/reporter', payload, None, template_context=explainer)
            structured('literature/reporter', payload, None, template_context=self.context())

        messages = [call.kwargs['json']['messages'] for call in post.call_args_list]
        for system, user in messages[:2]:
            self.assertIn('省略免责声明、防御性措辞', system['content'])
            self.assertIn('结尾用简短的核心答案收束', system['content'])
            self.assertEqual(json.loads(user['content']), payload)
        self.assertNotIn('说明能够确认什么、不能确认什么', messages[1][0]['content'])
        self.assertNotIn('省略免责声明、防御性措辞', messages[2][0]['content'])

    def test_incomplete_markdown_is_rejected(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        for prompt_id, content, reason in (
            ('literature/reporter', 'partial', 'length'),
            ('literature/researcher', 'partial', 'length'),
            ('literature/analyst', 'partial', 'length'),
            ('literature/planner', 'partial', 'content_filter'),
            ('literature/planner', '', 'length'),
            ('literature/planner', '  ', 'length'),
        ):
            response = self.response(content, finish_reason=reason)
            with self.subTest(prompt_id=prompt_id, content=content, reason=reason), \
                 patch('src.integrations.model.settings.model_config', return_value=config), \
                 patch('src.integrations.model.httpx.post', return_value=response):
                with self.assertRaises(StructuredOutputError):
                    structured(prompt_id, {}, None, template_context=self.context())

    def test_truncated_planner_preserves_visible_text_in_stream_and_json_responses(self):
        config = {'base_url': 'https://partial-planner.example/v1', 'model': 'test'}
        prefix = '# 研究计划\n\n先核实原始数据，再比较不同'
        request = httpx.Request('POST', config['base_url'] + '/chat/completions')
        chunks = [
            {'choices': [{'delta': {'content': prefix[:10]}}]},
            {'choices': [{'delta': {'content': prefix[10:]}}]},
            {'choices': [{'delta': {}, 'finish_reason': 'length'}]},
        ]
        encoded = ''.join('data: ' + json.dumps(chunk, ensure_ascii=False) + '\n\n' for chunk in chunks) + 'data: [DONE]\n\n'
        streamed = httpx.Response(200, request=request, headers={'content-type': 'text/event-stream'}, content=encoded.encode('utf-8'))
        events, details = [], []
        with patch('src.integrations.model.settings.model_config', return_value=config):
            with patch('src.integrations.model.httpx.post', return_value=self.response(prefix, finish_reason='length')) as post:
                direct = structured('literature/planner', {}, None, template_context=self.context())
            with patch('src.integrations.model.httpx.stream', return_value=nullcontext(streamed)) as stream:
                result = structured('literature/planner', {}, None, template_context=self.context(),
                                    on_stream=lambda kind, data: events.append((kind, data)),
                                    on_detail=lambda *args: details.append(args))
        self.assertIsInstance(direct, model_client.TruncatedPlan)
        self.assertIsInstance(result, model_client.TruncatedPlan)
        self.assertEqual(direct.text, prefix)
        self.assertEqual(result.text, prefix)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(stream.call_count, 1)
        self.assertEqual(''.join(data.get('text', '') for kind, data in events if kind == 'model.delta'), prefix)
        self.assertEqual(events[-1][0], 'model.completed')
        self.assertTrue(any(direction == 'output' and data.get('truncated') is True
                            for direction, _, _, data, _ in details))

    def test_truncated_native_action_and_background_remain_invalid(self):
        config = {'base_url': 'https://strict-partial.example/v1', 'model': 'test'}
        native = self.response('', finish_reason='length')
        partial_json = self.response('{"answer":"partial', finish_reason='length')
        with patch('src.integrations.model.settings.model_config', return_value=config):
            with patch('src.integrations.model.httpx.post', return_value=native) as post:
                with self.assertRaises(StructuredOutputError):
                    structured('literature/researcher', {'phase': 'act'}, ResearchActionOutput,
                               template_context=self.context(), native_tools=self.native_tools())
                self.assertEqual(post.call_count, 1)
            with patch('src.integrations.model.httpx.post', return_value=partial_json) as post:
                with self.assertRaises(StructuredOutputError):
                    structured('literature/background_investigator', {'phase': 'query'}, Output,
                               template_context=self.context())
                self.assertEqual(post.call_count, 1)

    def test_planner_gets_local_filenames_and_role_without_rendering_context_values_again(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        context = self.context(
            '科研计划制定者', 'paper',
            [{'name': 'search_papers', 'description': '只检索允许范围内的论文', 'input_schema': {'type': 'object'}}],
            ['<研究图表>.pdf {{ CURRENT_TIME }}'],
        )
        context['CURRENT_TIME'] = 'forged time'
        context['OUTPUT_SCHEMA'] = 'forged schema'
        payload = {'question': 'private question {{ CURRENT_TIME }}', 'history': ['{{ OUTPUT_SCHEMA }}'], 'local_papers': ['<研究图表>.pdf {{ CURRENT_TIME }}']}
        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
            structured('literature/planner', payload, Output, template_context=context)
        system, user = post.call_args.kwargs['json']['messages']
        self.assertIn('科研计划制定者', system['content'])
        self.assertIn('paper', system['content'])
        self.assertIn('研究要求', system['content'])
        self.assertNotIn('search_papers', system['content'])
        self.assertNotIn('只检索允许范围内的论文', system['content'])
        self.assertNotIn('<研究图表>.pdf {{ CURRENT_TIME }}', system['content'])
        self.assertNotIn('forged time', system['content'])
        self.assertNotIn('forged schema', system['content'])
        self.assertNotIn('private question', system['content'])
        self.assertEqual(json.loads(user['content']), payload)
        self.assertIn('{{ CURRENT_TIME }}', user['content'])
        self.assertIn('{{ OUTPUT_SCHEMA }}', user['content'])

    def test_web_and_paper_researcher_identity_is_selected_by_search_mode(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        modes = [('web', '网页研究重点'), ('paper', '论文研究重点')]
        with patch('src.integrations.model.settings.model_config', return_value=config):
            for mode, identity in modes:
                with self.subTest(mode=mode), patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
                    structured('literature/researcher', {}, Output, template_context=self.context('专业研究者', mode))
                system = post.call_args.kwargs['json']['messages'][0]['content']
                self.assertIn(identity, system)

    def test_reporter_prompt_follows_mainline_and_marks_partial_evidence(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        with patch('src.integrations.model.settings.model_config', return_value=config):
            for mode, expected, other in [('paper', '以研究论文及相关原始材料作为主要证据', '围绕问题核查事实、时间'), ('web', '围绕问题核查事实、时间', '以研究论文及相关原始材料作为主要证据')]:
                with self.subTest(mode=mode), patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
                    structured('literature/reporter', {'evidence_omitted_count': 1}, Output, template_context=self.context('reporter', mode))
                system, user = post.call_args.kwargs['json']['messages']
                self.assertIn(expected, system['content'])
                self.assertNotIn(other, system['content'])
                self.assertIn('evidence_omitted_count', system['content'])
                self.assertEqual(json.loads(user['content'])['evidence_omitted_count'], 1)

    def test_time_and_schema_cannot_be_overridden_and_retry_gets_fresh_time(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        times = [
            datetime(2027, 1, 1, 0, 0, 1, tzinfo=timezone(timedelta(hours=8))),
            datetime(2027, 1, 1, 0, 0, 2, tzinfo=timezone(timedelta(hours=8))),
        ]
        sent = []

        def post(url, **kwargs):
            sent.append(kwargs['json'])
            content = '{broken' if len(sent) == 1 else '{"answer":"ok"}'
            return self.response(content)

        context = self.context('直答分流者')
        context.update({'CURRENT_TIME': 'forged', 'OUTPUT_SCHEMA': 'forged'})
        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.datetime') as clock, patch('src.integrations.model.httpx.post', side_effect=post):
            clock.now.side_effect = times
            result = structured('runtime/dispatcher', {'question': 'hello'}, Output, template_context=context)
        self.assertEqual(result.answer, 'ok')
        first = sent[0]['messages'][0]['content']
        second = sent[1]['messages'][0]['content']
        self.assertIn(times[0].isoformat(timespec='seconds'), first)
        self.assertIn(times[1].isoformat(timespec='seconds'), second)
        self.assertNotIn('forged', first + second)
        self.assertIn('validation_feedback', sent[1]['messages'][2]['content'])

    def test_undefined_template_variable_fails_before_http_request(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        undefined_template = PROMPT_ENV.from_string('{{ missing_template_value }}')
        with patch('src.integrations.model.settings.model_config', return_value=config), patch.object(PROMPT_ENV, 'get_template', return_value=undefined_template), patch('src.integrations.model.httpx.post') as post:
            with self.assertRaises(UndefinedError):
                structured('runtime/dispatcher', {}, Output, template_context=self.context())
        post.assert_not_called()

    def test_unknown_prompt_id_is_rejected_without_http(self):
        with patch('src.integrations.model.settings.model_config', return_value={'base_url': 'https://example.invalid/v1', 'model': 'test'}), patch('src.integrations.model.httpx.post') as post:
            with self.assertRaisesRegex(ValueError, '未知模型提示词 ID'):
                structured('runtime/not-a-node', {}, Output)
        post.assert_not_called()

    def test_one_safe_schema_correction_preserves_role_context_and_options(self):
        class StrictOutput(BaseModel):
            model_config = ConfigDict(extra='forbid')
            answer: str

        config = {'base_url': 'https://example.invalid/v1', 'model': 'default', 'api_key': 'secret-key'}
        sent = []

        def post(url, **kwargs):
            sent.append(kwargs['json'])
            content = '{"answer":"ok","private-field-name":"private-value"}' if len(sent) == 1 else '{"answer":"ok"}'
            return self.response(content)

        context = self.context('dispatcher', 'none')
        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.httpx.post', side_effect=post), self.assertLogs('src.integrations.model', level='INFO') as logs:
            result = structured('runtime/dispatcher', {'question': 'private question'}, StrictOutput,
                                model_options={'model_name': 'chosen', 'reasoning_effort': 'high'}, template_context=context)
        self.assertEqual(result.answer, 'ok')
        diagnostic = self.diagnostics_mock.call_args.kwargs
        self.assertEqual(diagnostic['response'], '{"answer":"ok","private-field-name":"private-value"}')
        self.assertEqual(diagnostic['secrets'], ('secret-key',))
        self.assertEqual(len(sent), 2)
        self.assertEqual(len(sent[0]['messages']), 2)
        first_prompt_body = sent[0]['messages'][0]['content'].split('\n---\n', 1)[1]
        second_prompt_body = sent[1]['messages'][0]['content'].split('\n---\n', 1)[1]
        self.assertEqual(first_prompt_body, second_prompt_body)
        self.assertEqual(json.loads(sent[1]['messages'][2]['content'])['validation_feedback'], [{'type': 'extra_forbidden', 'path': ['*']}])
        for request in sent:
            self.assertEqual((request['model'], request['reasoning_effort']), ('chosen', 'high'))
        feedback_and_logs = sent[1]['messages'][2]['content'] + ' '.join(logs.output)
        for secret in ('secret-key', 'private-field-name', 'private-value', 'private question'):
            self.assertNotIn(secret, feedback_and_logs)

    def test_nested_array_index_survives_safe_feedback(self):
        class Item(BaseModel):
            model_config = ConfigDict(extra='forbid')
            value: str

        class Nested(BaseModel):
            items: list[Item]

        sent = []

        def post(url, **kwargs):
            sent.append(kwargs['json'])
            content = '{"items":[{"value":"ok","private-key":"secret"}]}' if len(sent) == 1 else '{"items":[{"value":"ok"}]}'
            return self.response(content)

        with patch('src.integrations.model.settings.model_config', return_value={'base_url': 'https://example.invalid/v1', 'model': 'test'}), patch('src.integrations.model.httpx.post', side_effect=post):
            structured('runtime/dispatcher', {}, Nested, template_context=self.context())
        messages = sent[1]['messages']
        feedback = json.loads(messages[2]['content'])['validation_feedback']
        self.assertEqual(feedback, [{'type': 'extra_forbidden', 'path': ['items', 0, '*']}])
        self.assertNotIn('private-key', messages[2]['content'])
        self.assertNotIn('secret', messages[2]['content'])
        self.assertIn('零基序号', messages[0]['content'])

    def test_invalid_response_retries_only_once_and_http_failure_never_retries(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        with patch('src.integrations.model.settings.model_config', return_value=config):
            with patch('src.integrations.model.httpx.post', return_value=self.response('{}')) as post:
                with self.assertRaisesRegex(StructuredOutputError, '结构化结果无效'):
                    structured('runtime/dispatcher', {}, Output, template_context=self.context())
                self.assertEqual(post.call_count, 2)
            with patch('src.integrations.model.httpx.post', return_value=self.response('private body', status=503)) as post:
                with self.assertRaisesRegex(ModelServiceError, r'模型服务请求失败 \(HTTP 503\)') as error:
                    structured('runtime/dispatcher', {}, Output, template_context=self.context())
                self.assertNotIsInstance(error.exception, StructuredOutputError)
                self.assertEqual(post.call_count, 1)
                self.assertEqual(self.diagnostics_mock.call_args.kwargs['kind'], 'http_error')
                self.assertNotIn('response', self.diagnostics_mock.call_args.kwargs)

    def test_report_failure_categories_are_derived_from_protocol(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        with patch('src.integrations.model.settings.model_config', return_value=config):
            for status, category in [(429, 'rate_limit'), (401, 'auth'), (403, 'auth'), (503, 'service'), (408, 'timeout'), (404, 'not_found'), (400, 'bad_request'), (413, 'context_length')]:
                with self.subTest(status=status), patch('src.integrations.model.httpx.post', return_value=self.response('private', status=status)):
                    with self.assertRaises(ModelServiceError) as error:
                        structured('literature/reporter', {}, None, template_context=self.context())
                    self.assertEqual(error.exception.category, category)

            for code, category in [('model_not_found', 'model_not_found'), ('context_length_exceeded', 'context_length'), ('secret model_not_found', 'bad_request')]:
                response = httpx.Response(400, request=httpx.Request('POST', config['base_url']),
                    json={'error': {'code': code, 'message': 'private'}})
                with self.subTest(code=code), patch('src.integrations.model.httpx.post', return_value=response):
                    with self.assertRaises(ModelServiceError) as error:
                        structured('literature/reporter', {}, None, template_context=self.context())
                    self.assertEqual(error.exception.category, category)
            for finish, content, category in [('length', 'partial', 'length'), ('content_filter', '', 'filtered'), ('stop', '', 'empty')]:
                response = httpx.Response(200, request=httpx.Request('POST', config['base_url']),
                    json={'choices': [{'message': {'content': content}, 'finish_reason': finish}]})
                with self.subTest(category=category), patch('src.integrations.model.httpx.post', return_value=response):
                    with self.assertRaises(StructuredOutputError) as error:
                        structured('literature/reporter', {}, None, template_context=self.context())
                    self.assertEqual(error.exception.category, category)

    def test_error_categories_skip_unneeded_bodies_and_tolerate_malformed_json(self):
        for status in (401, 403, 408, 429, 500):
            response = httpx.Response(status, request=httpx.Request('POST', 'https://example.invalid'))
            with self.subTest(status=status), patch.object(response, 'read', side_effect=AssertionError('unexpected read')):
                model_client._model_http_failure_category(response)
        response = httpx.Response(400, request=httpx.Request('POST', 'https://example.invalid'), content=b'{')
        self.assertEqual(model_client._model_http_failure_category(response), 'bad_request')
        with patch('src.integrations.model.json.loads', side_effect=RecursionError):
            self.assertEqual(model_client._model_http_failure_category(response), 'bad_request')

    def test_corrected_validation_failure_writes_replayable_diagnostic(self):
        from src.agents.literature import DispatcherOutput
        from src.infrastructure.diagnostics import diagnostic_scope
        from scripts.replay_diagnostic import replay

        self.diagnostics.stop()
        invalid = '{"needs_research":"invalid-boolean","reason":"simple","answer":"hello"}'
        valid = '{"needs_research":false,"reason":"simple","answer":"ok"}'
        responses = [invalid, valid]

        def post(url, **kwargs):
            return self.response(responses.pop(0))

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'TUFA_DATA_DIR': directory}), patch('src.infrastructure.settings._local', return_value={}), patch('src.integrations.model.settings.model_config', return_value={'base_url': 'https://example.invalid/v1', 'model': 'test', 'api_key': 'private-key'}), patch('src.integrations.model.httpx.post', side_effect=post):
            with diagnostic_scope(run_id=42):
                result = structured('runtime/dispatcher', {'question': 'hello'}, DispatcherOutput, template_context=self.context())
            self.assertEqual(result.answer, 'ok')
            files = list((Path(directory) / 'diagnostics').glob('*.json'))
            self.assertEqual(len(files), 1)
            artifact_text = files[0].read_text(encoding='utf-8')
            self.assertNotIn('private-key', artifact_text)
            artifact = json.loads(artifact_text)
            self.assertEqual(artifact['context']['run_id'], 42)
            self.assertEqual(artifact['context']['prompt_id'], 'runtime/dispatcher')
            self.assertEqual(artifact['payload'], {'question': 'hello'})
            self.assertTrue(replay(artifact).startswith('复现'))

    def test_template_loads_outside_repository_root_and_optional_context_has_safe_defaults(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        original_cwd = Path.cwd()
        try:
            os.chdir(Path(__file__).resolve().parent)
            with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
                self.assertEqual(structured('runtime/dispatcher', {'question': 'test'}, Output).answer, 'ok')
            system = post.call_args.kwargs['json']['messages'][0]['content']
            self.assertTrue(system.startswith('---\nCURRENT_TIME: '))
            self.assertNotIn('（无可调用工具）', system)
        finally:
            os.chdir(original_cwd)

    def test_dispatcher_prompt_uses_trusted_research_mode_context(self):
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
            structured(
                'runtime/dispatcher', {'question': 'safe payload'}, Output,
                template_context=self.context(research_mode='quick'),
            )
        system = post.call_args.kwargs['json']['messages'][0]['content']
        user = post.call_args.kwargs['json']['messages'][1]['content']
        self.assertIn('当前是快速探索模式', system)
        self.assertIn('answer', system)
        self.assertEqual(json.loads(user), {'question': 'safe payload'})

    def test_missing_config_never_calls_http(self):
        with patch('src.integrations.model.settings.model_config', return_value={}), patch('src.integrations.model.httpx.post') as post:
            with self.assertRaisesRegex(RuntimeError, '设置'):
                structured('runtime/dispatcher', {}, Output)
            post.assert_not_called()

    def test_http_error_does_not_expose_key_or_body(self):
        response = self.response('secret-key', status=401)
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test', 'api_key': 'secret-key'}
        with patch('src.integrations.model.settings.model_config', return_value=config), patch('src.integrations.model.httpx.post', return_value=response), self.assertLogs('src.integrations.model', level='INFO') as logs:
            with self.assertRaises(RuntimeError) as error:
                structured('runtime/dispatcher', {}, Output)
        self.assertNotIn('secret-key', str(error.exception))
        self.assertNotIn('secret-key', ' '.join(logs.output))
        self.assertIn('elapsed_ms=', ' '.join(logs.output))
        self.assertIn('401', str(error.exception))

    def test_model_usage_is_logged_with_task_and_prompt_without_sensitive_text(self):
        response = self.response()
        body = response.json()
        body['usage'] = {
            'prompt_tokens': 120,
            'completion_tokens': 24,
            'total_tokens': 144,
            'prompt_tokens_details': {'cached_tokens': 18},
            'completion_tokens_details': {'reasoning_tokens': 7},
        }
        response = httpx.Response(200, request=response.request, json=body)
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.post', return_value=response), \
             patch('src.integrations.model.diagnostic_context', return_value={'run_id': 42}), \
             self.assertLogs('src.integrations.model', level='INFO') as logs:
            structured('runtime/dispatcher', {'question': 'private research question'}, Output,
                       template_context=self.context())

        output = ' '.join(logs.output)
        self.assertIn('run_id=42', output)
        self.assertIn('prompt_id=runtime/dispatcher', output)
        self.assertIn('attempt=1', output)
        self.assertIn('prompt_tokens=120', output)
        self.assertIn('completion_tokens=24', output)
        self.assertIn('total_tokens=144', output)
        self.assertIn('cached_tokens=18', output)
        self.assertIn('reasoning_tokens=7', output)
        self.assertIn('input_chars=', output)
        self.assertNotIn('private research question', output)

    def test_invalid_structured_response_logs_usage_for_each_response_attempt(self):
        response = httpx.Response(
            200,
            request=httpx.Request('POST', 'https://example.invalid/v1/chat/completions'),
            json={
                'choices': [{'message': {'content': '{}'}}],
                'usage': {'prompt_tokens': 100, 'completion_tokens': 5, 'total_tokens': 105},
            },
        )
        measured = []
        with model_client.track_token_usage(measured.append), \
             patch('src.integrations.model.settings.model_config', return_value={'base_url': 'https://example.invalid/v1', 'model': 'test'}), \
             patch('src.integrations.model.httpx.post', return_value=response) as post, \
             patch('src.integrations.model.diagnostic_context', return_value={'run_id': 9}), \
             self.assertLogs('src.integrations.model', level='INFO') as logs:
            with self.assertRaises(StructuredOutputError):
                structured('runtime/dispatcher', {'question': 'test'}, Output,
                           template_context=self.context())

        output = '\n'.join(logs.output)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(output.count('model_call invalid'), 2)
        self.assertEqual(output.count('run_id=9'), 4)
        self.assertEqual(output.count('prompt_tokens=100'), 2)
        self.assertEqual(output.count('completion_tokens=5'), 2)
        self.assertEqual(output.count('total_tokens=105'), 2)
        self.assertEqual(measured, [105, 105])

    def test_streaming_reads_only_sse_content_and_coalesces_small_chunks(self):
        request = httpx.Request('POST', 'https://example.invalid/v1/chat/completions')
        events = [
            {'choices': [{'delta': {'reasoning_content': 'private reasoning', 'content': '{"ans'}}]},
            {'choices': [{'delta': {'reasoning_content': 'more private reasoning', 'content': 'wer":"'}}]},
            {'choices': [{'delta': {'content': 'ok"}'}}]},
            {'choices': [], 'usage': {'prompt_tokens': 11, 'completion_tokens': 4}},
        ]
        payload = ''.join('data: ' + json.dumps(event) + '\n\n' for event in events) + 'data: [DONE]\n\n'
        response = httpx.Response(200, request=request, headers={'content-type': 'text/event-stream'}, content=payload)
        observed = []
        measured = []
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test', 'api_key': 'private-key'}
        with model_client.track_token_usage(measured.append), \
             patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.stream', return_value=nullcontext(response)) as stream, \
             self.assertLogs('src.integrations.model', level='INFO') as logs:
            result = structured('literature/researcher', {'phase': 'act', 'question': 'private prompt'}, Output,
                                on_stream=lambda kind, data: observed.append((kind, data)))

        self.assertEqual(result.answer, 'ok')
        body = stream.call_args.kwargs['json']
        self.assertTrue(body['stream'])
        self.assertEqual(body['stream_options'], {'include_usage': True})
        self.assertEqual(measured, [15])
        self.assertEqual([kind for kind, _ in observed], ['model.started', 'model.delta', 'model.completed'])
        self.assertEqual(''.join(data['text'] for kind, data in observed if kind == 'model.delta'), '{"answer":"ok"}')
        self.assertTrue(all(data['attempt'] == 1 and data['phase'] == 'act' for _, data in observed))
        public_events = json.dumps(observed, ensure_ascii=False)
        self.assertNotIn('private reasoning', public_events)
        self.assertNotIn('private prompt', public_events)
        self.assertIn('prompt_tokens=11', ' '.join(logs.output))

    def test_stream_mode_accepts_ordinary_json_when_provider_ignores_stream_flag(self):
        response = httpx.Response(
            200,
            request=httpx.Request('POST', 'https://example.invalid/v1/chat/completions'),
            headers={'content-type': 'application/json'},
            stream=httpx.ByteStream(json.dumps({'choices': [{'message': {'content': '{"answer":"ok"}'}}]}).encode()),
        )
        observed = []
        with patch('src.integrations.model.settings.model_config', return_value={'base_url': 'https://example.invalid/v1', 'model': 'test'}), \
             patch('src.integrations.model.httpx.stream', return_value=nullcontext(response)) as stream:
            result = structured('runtime/dispatcher', {'phase': 'query'}, Output,
                                on_stream=lambda kind, data: observed.append((kind, data)))

        self.assertEqual(result.answer, 'ok')
        self.assertEqual([kind for kind, _ in observed], ['model.started', 'model.delta', 'model.completed'])
        self.assertEqual(observed[1][1]['text'], '{"answer":"ok"}')
        self.assertTrue(stream.call_args.kwargs['json']['stream'])

    def test_stream_mode_retries_without_stream_only_after_explicit_parameter_rejection(self):
        rejected = httpx.Response(
            400,
            request=httpx.Request('POST', 'https://example.invalid/v1/chat/completions'),
            headers={'content-type': 'application/json'},
            stream=httpx.ByteStream(json.dumps({'error': {'message': 'Unsupported parameter: stream', 'param': 'stream'}}).encode()),
        )
        observed = []
        with patch('src.integrations.model.settings.model_config', return_value={'base_url': 'https://example.invalid/v1', 'model': 'test'}), \
             patch('src.integrations.model.httpx.stream', return_value=nullcontext(rejected)) as stream, \
             patch('src.integrations.model.httpx.post', return_value=self.response()) as post:
            result = structured('runtime/dispatcher', {}, Output,
                                on_stream=lambda kind, data: observed.append((kind, data)))
        self.assertEqual(result.answer, 'ok')
        self.assertEqual(stream.call_count, 1)
        self.assertNotIn('stream', post.call_args.kwargs['json'])
        self.assertNotIn('stream_options', post.call_args.kwargs['json'])
        self.assertEqual([kind for kind, _ in observed], ['model.started', 'model.delta', 'model.completed'])

    def test_usage_option_rejection_keeps_streaming(self):
        request = httpx.Request('POST', 'https://example.invalid/v1/chat/completions')
        rejection = httpx.Response(400, request=request, json={
            'error': {'message': 'stream_options is not supported', 'param': 'stream_options'},
        })
        sent = []

        def stream(*args, json, **kwargs):
            sent.append(dict(json))
            return nullcontext(rejection if 'stream_options' in json else self.response())

        config = {'base_url': 'https://example.invalid/v1', 'model': 'test'}
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.stream', side_effect=stream):
            result = structured('runtime/dispatcher', {}, Output, on_stream=lambda *_: None)
            self.assertEqual(result.answer, 'ok')
            structured('runtime/dispatcher', {}, Output, on_stream=lambda *_: None)
        self.assertEqual([body['stream'] for body in sent], [True, True, True])
        self.assertEqual(['stream_options' in body for body in sent], [True, False, False])

    def test_streaming_redacts_known_key_even_when_split_across_sse_chunks(self):
        request = httpx.Request('POST', 'https://example.invalid/v1/chat/completions')
        secret = 'the-secret-key'
        content = '{"answer":"12345678901234567890' + secret + '"}'
        chunks = [content[:40], content[40:]]
        encoded = ''.join(
            'data: ' + json.dumps({'choices': [{'delta': {'content': chunk}}]}) + '\n\n'
            for chunk in chunks
        ) + 'data: [DONE]\n\n'
        response = httpx.Response(200, request=request, headers={'content-type': 'text/event-stream'}, content=encoded)
        observed = []
        config = {'base_url': 'https://example.invalid/v1', 'model': 'test', 'api_key': secret}
        with patch('src.integrations.model.settings.model_config', return_value=config), \
             patch('src.integrations.model.httpx.stream', return_value=nullcontext(response)):
            result = structured('runtime/dispatcher', {}, Output,
                                on_stream=lambda kind, data: observed.append((kind, data)))
        self.assertIn(secret, result.answer)
        emitted = ''.join(data['text'] for kind, data in observed if kind == 'model.delta')
        self.assertNotIn(secret, emitted)
        self.assertIn('[REDACTED]', emitted)

    def test_stream_validation_retry_has_distinct_attempt_and_transport_failure_is_not_retried(self):
        request = httpx.Request('POST', 'https://example.invalid/v1/chat/completions')

        def sse(content):
            body = 'data: ' + json.dumps({'choices': [{'delta': {'content': content}}]}) + '\n\ndata: [DONE]\n\n'
            return httpx.Response(200, request=request, headers={'content-type': 'text/event-stream'}, content=body)

        responses = [sse('{}'), sse('{"answer":"ok"}')]
        observed = []
        with patch('src.integrations.model.settings.model_config', return_value={'base_url': 'https://example.invalid/v1', 'model': 'test'}), \
             patch('src.integrations.model.httpx.stream', side_effect=lambda *args, **kwargs: nullcontext(responses.pop(0))) as stream:
            result = structured('runtime/dispatcher', {}, Output,
                                on_stream=lambda kind, data: observed.append((kind, data)))
        self.assertEqual(result.answer, 'ok')
        self.assertEqual(stream.call_count, 2)
        self.assertEqual([data['attempt'] for kind, data in observed if kind == 'model.started'], [1, 2])
        self.assertEqual([data['attempt'] for kind, data in observed if kind == 'model.completed'], [2])
        self.assertEqual([data['attempt'] for kind, data in observed if kind == 'model.failed'], [1])

        partial = unittest.mock.Mock()
        partial.headers = {'content-type': 'text/event-stream'}
        partial.status_code = 200
        partial.raise_for_status.return_value = None

        def interrupted_lines():
            yield 'data: ' + json.dumps({'choices': [{'delta': {'content': '{"answer"'}}]})
            raise httpx.ReadTimeout('private timeout detail')

        partial.iter_lines.return_value = interrupted_lines()
        failed_events = []
        with patch('src.integrations.model.settings.model_config', return_value={'base_url': 'https://example.invalid/v1', 'model': 'test'}), \
             patch('src.integrations.model.httpx.stream', return_value=nullcontext(partial)) as stream:
            with self.assertRaises(ModelServiceError):
                structured('runtime/dispatcher', {}, Output,
                           on_stream=lambda kind, data: failed_events.append((kind, data)))
        self.assertEqual(stream.call_count, 1)
        self.assertEqual([kind for kind, _ in failed_events], ['model.started', 'model.delta', 'model.failed'])
        self.assertNotIn('private timeout detail', json.dumps(failed_events))


if __name__ == '__main__':
    unittest.main()
