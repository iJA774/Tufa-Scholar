"""Single worker that executes retrieval jobs in order."""

import argparse
import json
import logging
import re
import time
from threading import Event

from src.persistence import repository
from src.tools import ToolContext, ToolRegistry
from src.persistence.storage import initialize_storage
from src.infrastructure.logging_setup import configure_logging, safe_stack
from src.infrastructure.diagnostics import diagnostic_scope, redact_diagnostic
from src.integrations.model import ModelServiceError, StructuredOutputError, track_token_usage


def run_once():
    task = repository.claim_task()
    if task is None:
        retry = repository.claim_visualization()
        if retry is None:
            return False
        from src.agents.visualizer import generate
        try:
            with (
                diagnostic_scope(run_id=retry['run_id']),
                track_token_usage(lambda total: repository.add_visualization_tokens(retry['report_id'], total)),
            ):
                result = generate(retry['content'], retry, question=retry['query'])
        except Exception as exc:
            logging.getLogger('tufa.worker').warning('visualizer_retry_failed type=%s', type(exc).__name__)
            result = {'version': 1, 'status': 'failed', 'figures': []}
        repository.finish_visualization(retry['report_id'], retry['attempt'], result)
        return True
    log = logging.getLogger('tufa.worker')
    started = time.monotonic()
    log.info('task_start run_id=%s project_id=%s source=%s collection_id=%s', task['id'], task['project_id'], task['source'], task.get('collection_id'))
    try:
        if task.get('kind') == 'chat':
            from src.agents.literature import run
            run_id = task['id']
            research = {key: task.get(key) for key in (
                'query', 'project_id', 'source', 'paper_ids', 'model_name', 'reasoning_effort', 'research_mode',
                'report_format', 'research_depth', 'prefer_primary_evidence', 'relevance_filter', 'network_search', 'local_literature'
            )}
            history = [] if task['source'] == 'collection' else repository.task_history(task['id'])
            reporter_completed = False

            def save_event(kind, data):
                nonlocal reporter_completed
                repository.record_research_event(run_id, kind, data)
                if kind == 'node.completed' and data.get('node') == 'reporter':
                    reporter_completed = True

            def save_detail(metadata, value, *, secrets=()):
                try:
                    strip_thought = metadata['kind'] in ('model', 'node') and metadata['direction'] != 'input'
                    detail = redact_diagnostic({'name': metadata['name'], 'value': value}, secrets=secrets, strip_thought=strip_thought)
                    safe_metadata = {**metadata, 'name': detail['name'][:200]}
                    repository.record_research_detail(run_id, safe_metadata, detail['value'])
                except Exception as exc:
                    log.warning('research_detail_write_failed run_id=%s type=%s', run_id, type(exc).__name__)

            with (
                diagnostic_scope(run_id=run_id, project_id=task['project_id']),
                track_token_usage(lambda total: repository.add_conversation_tokens(run_id, total)),
            ):
                content, evidence = run(
                    research, history=history,
                    on_stage=lambda stage: repository.update_stage(task['id'], stage),
                    on_subtask=lambda note: repository.record_subtask(task['id'], note),
                    on_event=save_event,
                    on_detail=save_detail,
                )
                visualization = None
                if reporter_completed:
                    repository.update_stage(run_id, 'visualizer')
                    repository.record_research_event(run_id, 'node.started', {'node': 'visualizer'})
                    try:
                        from src.agents.visualizer import generate
                        visualization = generate(content, research, question=research['query'])
                    except Exception as exc:
                        log.warning('visualizer_failed run_id=%s type=%s', run_id, type(exc).__name__)
                        visualization = {'version': 1, 'status': 'failed', 'figures': []}
                    repository.record_research_event(run_id, 'node.completed', {'node': 'visualizer'})
            repository.finish_chat_task(task['id'], content, evidence, visualization)
        else:
            result = ToolRegistry().invoke('search_papers', {'query': task['query']}, context=ToolContext(task['project_id'], task['source']))
            repository.finish_task(task["id"], result)
        log.info('task_complete run_id=%s elapsed_ms=%.1f', task['id'], (time.monotonic()-started)*1000)
    except Exception as exc:
        log.error('task_failed run_id=%s type=%s elapsed_ms=%.1f stack=%s', task['id'], type(exc).__name__, (time.monotonic()-started)*1000, safe_stack(exc))
        message = str(exc)
        safe_errors = {
            '请先在设置中配置模型地址和模型名称',
            '模型服务连接失败或超时，请检查设置',
            '模型返回的结构化结果无效',
            'OpenAlex 请求失败；请检查网络或稍后重试',
            '网页检索失败，无法获取证据，请检查搜索设置或稍后重试。',
        }
        safe_http = re.fullmatch(r'(?:模型服务请求失败 \(HTTP [0-9]{3}\)|OpenAlex 请求失败 \(HTTP [0-9]{3}\)；请检查网络、额度或 OPENALEX_API_KEY)', message)
        if message not in safe_errors and not safe_http:
            message = '任务执行失败，请查看 worker 日志'
        if task.get('kind') == 'chat':
            suggestions = {
                '请先在设置中配置模型地址和模型名称': '请在设置中填写模型服务地址和模型名称后重试。',
                '模型服务连接失败或超时，请检查设置': '请检查模型服务地址和网络连接，或稍后重试。',
                '模型返回的结构化结果无效': '请更换支持结构化输出的模型，或降低研究深度后重试。',
            }
            model_failures = {
                'timeout': ('模型服务响应超时。', '请稍后重试，或降低研究深度后重试。'),
                'network': ('无法连接模型服务。', '请检查模型服务地址和网络连接后重试。'),
                'rate_limit': ('模型服务触发限流或额度不足。', '请检查服务额度，等待一段时间后重试。'),
                'auth': ('模型服务的密钥或访问权限不可用。', '请检查 API 密钥和模型访问权限后重试。'),
                'model_not_found': ('模型不存在或无法访问。', '请检查手动填写的模型 ID 及访问权限，或选择其他模型。'),
                'not_found': ('模型服务地址或模型不可用。', '请检查模型服务地址和手动填写的模型 ID。'),
                'context_length': ('输入超出模型长度限制。', '请缩短问题或降低研究深度后重试。'),
                'bad_request': ('模型服务无法处理本次请求。', '请检查模型设置，或更换支持所需功能的模型。'),
            }
            output_failures = {
                'length': ('模型输出达到长度限制。', '请缩短问题或降低研究深度后重试。'),
                'filtered': ('模型输出受到服务限制。', '请调整问题表述或更换模型后重试。'),
                'empty': ('模型返回了空内容。', '请稍后重试，或更换模型。'),
            }
            if isinstance(exc, ModelServiceError):
                message, suggestion = model_failures.get(exc.category, ('模型服务暂时不可用。', '请检查模型设置，或稍后重试。'))
            elif isinstance(exc, StructuredOutputError):
                message, suggestion = output_failures.get(exc.category, ('模型返回的内容无法使用。', '请更换模型或稍后重试。'))
            elif safe_http and message.startswith('模型服务'):
                message = '模型服务未能处理本次请求。'
                suggestion = '请检查模型服务地址、密钥、模型 ID 和访问权限后重试。'
            elif safe_http:
                message = '文献检索服务未能处理本次请求。'
                suggestion = '请检查网络和检索服务额度，或稍后重试。'
            else:
                suggestion = suggestions.get(message, '请检查网络和相关服务设置，或稍后重试。')
            repository.fail_task(task['id'], message, event={'message': message, 'suggestion': suggestion})
        else:
            repository.fail_task(task['id'], message)
    return True

def main():
    parser = argparse.ArgumentParser(description="Tufa Scholar single worker")
    parser.add_argument("--check", action="store_true", help="Check storage and exit")
    parser.add_argument("--once", action="store_true", help="Process at most one task and exit")
    args = parser.parse_args()
    status = initialize_storage()
    if args.check:
        print(json.dumps({"status": "ready", "database": status}, ensure_ascii=False))
        return

    configure_logging('worker')
    repository.interrupt_running_tasks()
    if args.once:
        run_once()
        return
    logging.getLogger('tufa.worker').info('worker_ready')
    try:
        stop = Event()
        while True:
            if not run_once() and stop.wait(1):
                break
    except KeyboardInterrupt:
        logging.getLogger('tufa.worker').info('worker_stopped')


if __name__ == "__main__":
    main()
