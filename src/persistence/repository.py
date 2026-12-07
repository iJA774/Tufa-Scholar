"""Small shared repository for the API and single worker."""
import json
import logging
import re
from src.persistence.storage import connect_database


def _dict(row, cursor):
    return dict(zip((c[0] for c in cursor.description), row)) if row else None


def _one(db, sql, args=()):
    cur = db.execute(sql, args)
    return _dict(cur.fetchone(), cur)


def _all(db, sql, args=()):
    cur = db.execute(sql, args)
    return [_dict(row, cur) for row in cur.fetchall()]


def _paper(db, paper):
    if paper is None:
        return None
    paper['authors'] = json.loads(paper['authors'])
    paper['open_access'] = None if paper['open_access'] is None else bool(paper['open_access'])
    paper['versions'] = _all(db, 'SELECT id, paper_id, filename, text_status FROM paper_versions WHERE paper_id=? ORDER BY id', (paper['id'],))
    for version in paper['versions']:
        version['file_url'] = f"/paper-versions/{version['id']}/file"
    paper['source_level'] = ('full_text' if any(v['text_status'] == 'text_available' for v in paper['versions']) else ('abstract' if paper['abstract'] else 'metadata_only'))
    return paper


def list_projects():
    with connect_database() as db:
        return _all(db, 'SELECT id, name FROM projects WHERE id NOT IN (SELECT project_id FROM benchmark_runs) ORDER BY id')


def create_project(name):
    with connect_database() as db:
        cur = db.execute('INSERT INTO projects(name) VALUES (?)', (name,))
        db.commit()
        return {'id': cur.lastrowid, 'name': name}


def delete_project(project_id):
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        if not _one(db, 'SELECT id FROM projects WHERE id=? AND id NOT IN (SELECT project_id FROM benchmark_runs)', (project_id,)):
            return 'missing'
        if _one(db, "SELECT id FROM tasks WHERE project_id=? AND status='running' LIMIT 1", (project_id,)):
            return 'running'
        db.execute('DELETE FROM collection_papers WHERE collection_id IN (SELECT id FROM collections WHERE project_id=?)', (project_id,))
        db.execute('DELETE FROM collections WHERE project_id=?', (project_id,))
        db.execute('DELETE FROM reports WHERE project_id=?', (project_id,))
        db.execute('DELETE FROM messages WHERE conversation_id IN (SELECT id FROM conversations WHERE project_id=?)', (project_id,))
        db.execute('DELETE FROM tasks WHERE project_id=?', (project_id,))
        db.execute('DELETE FROM conversations WHERE project_id=?', (project_id,))
        db.execute('DELETE FROM project_papers WHERE project_id=?', (project_id,))
        db.execute('DELETE FROM projects WHERE id=?', (project_id,))
        db.commit()
        return 'deleted'


def project_exists(project_id):
    with connect_database() as db:
        return bool(_one(db, 'SELECT id FROM projects WHERE id=? AND id NOT IN (SELECT project_id FROM benchmark_runs)', (project_id,)))


def list_conversations(project_id):
    with connect_database() as db:
        conversations = _all(db, 'SELECT * FROM conversations WHERE project_id=? ORDER BY id', (project_id,))
        for conversation in conversations:
            conversation['pinned'] = bool(conversation['pinned'])
        return conversations


def list_all_conversations():
    with connect_database() as db:
        conversations = _all(db, """
            SELECT c.id, c.project_id, c.title, c.pinned, MAX(m.created_at) AS updated_at
            FROM conversations c
            LEFT JOIN messages m ON m.conversation_id=c.id
            WHERE c.project_id NOT IN (SELECT project_id FROM benchmark_runs)
            GROUP BY c.id
            ORDER BY c.pinned DESC, MAX(m.created_at) DESC, MAX(m.id) DESC, c.id DESC
        """)
        for conversation in conversations:
            conversation['pinned'] = bool(conversation['pinned'])
        return conversations


def create_conversation(project_id, title):
    with connect_database() as db:
        cur = db.execute('INSERT INTO conversations(project_id,title) VALUES (?,?)', (project_id,title))
        db.commit()
        return {'id': cur.lastrowid, 'project_id': project_id, 'title': title, 'pinned': False}


def update_conversation_pinned(conversation_id, pinned):
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('UPDATE conversations SET pinned=? WHERE id=? AND project_id NOT IN (SELECT project_id FROM benchmark_runs)', (int(pinned), conversation_id))
        conversation = _one(db, """
            SELECT c.id, c.project_id, c.title, c.pinned, MAX(m.created_at) AS updated_at
            FROM conversations c
            LEFT JOIN messages m ON m.conversation_id=c.id
            WHERE c.id=? AND c.project_id NOT IN (SELECT project_id FROM benchmark_runs)
            GROUP BY c.id
        """, (conversation_id,))
        db.commit()
        if conversation:
            conversation['pinned'] = bool(conversation['pinned'])
        return conversation


def _delete_conversation_history(db, conversation_ids_sql, args=()):
    # Retries point to earlier tasks in the same conversation.
    scope = f'({conversation_ids_sql})'
    db.execute(f'UPDATE tasks SET origin_run_id=NULL WHERE conversation_id IN {scope}', args)
    db.execute(f'DELETE FROM reports WHERE conversation_id IN {scope}', args)
    db.execute(f'DELETE FROM messages WHERE conversation_id IN {scope}', args)
    db.execute(f'DELETE FROM tasks WHERE conversation_id IN {scope}', args)
    db.execute(f'DELETE FROM conversations WHERE id IN {scope}', args)


def delete_conversation(conversation_id):
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        if not _one(db, 'SELECT id FROM conversations WHERE id=? AND project_id NOT IN (SELECT project_id FROM benchmark_runs)', (conversation_id,)):
            return 'missing'
        if _one(db, "SELECT id FROM tasks WHERE conversation_id=? AND status IN ('pending','running') LIMIT 1", (conversation_id,)):
            return 'active'

        _delete_conversation_history(db, 'SELECT id FROM conversations WHERE id=?', (conversation_id,))
        db.commit()
        return 'deleted'


def delete_all_conversations():
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        if _one(db, "SELECT t.id FROM tasks t JOIN conversations c ON c.id=t.conversation_id WHERE t.status IN ('pending','running') LIMIT 1"):
            return 'active'
        _delete_conversation_history(db, 'SELECT id FROM conversations')
        db.commit()
        return 'deleted'


def conversation_exists(project_id, conversation_id):
    with connect_database() as db:
        return bool(_one(db, 'SELECT id FROM conversations WHERE id=? AND project_id=?', (conversation_id, project_id)))


def list_papers(project_id):
    with connect_database() as db:
        return [_paper(db, p) for p in _all(db, 'SELECT p.* FROM papers p JOIN project_papers pp ON p.id=pp.paper_id WHERE pp.project_id=? ORDER BY p.id', (project_id,))]


def _normalize_doi(value):
    return re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', value.strip(), flags=re.I).lower() if value else None


def _normalize_arxiv(value):
    return re.sub(r'v\d+$', '', re.sub(r'^(?:https?://arxiv\.org/(?:abs|pdf)/|arxiv:\s*)', '', value.strip(), flags=re.I).lower().removesuffix('.pdf')) if value else None


def save_paper(project_id, metadata, version=None, collection_id=None):
    doi = _normalize_doi(metadata.get('doi'))
    arxiv = _normalize_arxiv(metadata.get('arxiv_id'))
    with connect_database() as db:
        if collection_id is not None:
            db.execute('BEGIN IMMEDIATE')
            if not _one(db, 'SELECT id FROM collections WHERE id=? AND project_id=?', (collection_id,project_id)):
                return None
        existing = None
        if version:
            existing = _one(db, 'SELECT p.* FROM papers p JOIN paper_versions v ON p.id=v.paper_id WHERE v.digest=?', (version['digest'],))
        by_doi = _one(db, 'SELECT * FROM papers WHERE doi=?', (doi,)) if doi else None
        by_arxiv = _one(db, 'SELECT * FROM papers WHERE arxiv_id=?', (arxiv,)) if arxiv else None
        matches = {p['id'] for p in (existing, by_doi, by_arxiv) if p}
        if len(matches) > 1:
            raise ValueError('文件、DOI 或 arXiv ID 对应不同文献')
        existing = existing or by_doi or by_arxiv
        if existing:
            paper_id = existing['id']
            # Fill absent identifiers and metadata without erasing previously saved information.
            db.execute("UPDATE papers SET title=?, doi=COALESCE(doi,?), arxiv_id=COALESCE(arxiv_id,?), abstract=COALESCE(abstract,?), year=COALESCE(year,?), authors=CASE WHEN authors='[]' AND ?!='[]' THEN ? ELSE authors END, source=COALESCE(source,?), open_access=COALESCE(open_access,?), pdf_url=COALESCE(pdf_url,?), original_url=COALESCE(original_url,?) WHERE id=?", (metadata.get('title') if not version else existing['title'], doi, arxiv, metadata.get('abstract'), metadata.get('year'), json.dumps(metadata.get('authors') or [], ensure_ascii=False), json.dumps(metadata.get('authors') or [], ensure_ascii=False), metadata.get('source'), metadata.get('open_access'), metadata.get('pdf_url'), metadata.get('original_url'), paper_id))
        else:
            cur = db.execute('INSERT INTO papers(title,doi,arxiv_id,abstract,year,authors,source,open_access,pdf_url,original_url) VALUES (?,?,?,?,?,?,?,?,?,?)', (metadata['title'],doi,arxiv,metadata.get('abstract'),metadata.get('year'),json.dumps(metadata.get('authors') or [], ensure_ascii=False),metadata.get('source'),metadata.get('open_access'),metadata.get('pdf_url'),metadata.get('original_url')))
            paper_id = cur.lastrowid
        db.execute('INSERT OR IGNORE INTO project_papers(project_id,paper_id) VALUES (?,?)', (project_id,paper_id))
        if collection_id is not None:
            db.execute('INSERT OR IGNORE INTO collection_papers VALUES (?,?)', (collection_id,paper_id))
        if version and not existing_version(db, version['digest']):
            cur = db.execute('INSERT INTO paper_versions(paper_id,filename,digest,path,text,text_status,pages_indexed) VALUES (?,?,?,?,?,?,?)', (paper_id,version['filename'],version['digest'],version['path'],version['text'],version['text_status'],int('pages' in version)))
            if 'pages' in version:
                db.executemany('INSERT INTO paper_pages(version_id,page,text) VALUES (?,?,?)', ((cur.lastrowid, n, text) for n, text in enumerate(version['pages'], 1)))
        elif version:
            db.execute('UPDATE paper_versions SET path=? WHERE digest=?', (version['path'], version['digest']))
        row = _one(db, 'SELECT * FROM papers WHERE id=?', (paper_id,))
        full_text = ' '.join(v['text'] for v in _all(db, 'SELECT text FROM paper_versions WHERE paper_id=?', (paper_id,)))
        db.execute('DELETE FROM paper_fts WHERE rowid=?', (paper_id,))
        db.execute('INSERT INTO paper_fts(rowid,title,abstract,full_text) VALUES (?,?,?,?)', (paper_id,row['title'],row['abstract'] or '',full_text))
        db.commit()
        return _paper(db, row)


def existing_version(db, digest):
    return _one(db, 'SELECT id FROM paper_versions WHERE digest=?', (digest,))


def update_version_path(digest, path):
    """Point only the matching version at an already verified snapshot."""
    with connect_database() as db:
        db.execute('UPDATE paper_versions SET path=? WHERE digest=?', (str(path), digest))
        db.commit()


def link_existing_version(project_id, digest):
    """Associate an already indexed immutable version with another project."""
    with connect_database() as db:
        row = db.execute('SELECT paper_id FROM paper_versions WHERE digest=?', (digest,)).fetchone()
        if not row:
            return None
        db.execute('INSERT OR IGNORE INTO project_papers(project_id,paper_id) VALUES (?,?)', (project_id, row[0]))
        db.commit()
        return row[0]


def version_file(version_id):
    with connect_database() as db:
        return _one(db, 'SELECT path, filename FROM paper_versions WHERE id=?', (version_id,))


def local_search(project_id, query, paper_ids=None):
    if paper_ids is not None and not paper_ids:
        return []
    terms = re.findall(r'\w+', query, flags=re.UNICODE)
    if not terms:
        return []
    match = ' OR '.join('"' + term + '"' for term in terms)
    with connect_database() as db:
        scope = '' if paper_ids is None else ' AND p.id IN (' + ','.join('?' for _ in paper_ids) + ')'
        rows = _all(db, 'SELECT p.* FROM paper_fts JOIN papers p ON p.id=paper_fts.rowid JOIN project_papers pp ON pp.paper_id=p.id WHERE pp.project_id=? AND paper_fts MATCH ?' + scope + ' ORDER BY bm25(paper_fts), p.id LIMIT 20', (project_id, match, *(paper_ids or [])))
        return [_paper(db, row) for row in rows]


def _task(row):
    if row and row['result'] is not None:
        row['result'] = json.loads(row['result'])
    if row:
        row['subtasks'] = json.loads(row.get('subtasks') or '[]')
    if row and row.get('paper_ids') is not None:
        row['paper_ids'] = json.loads(row['paper_ids'])
    if row and 'prefer_primary_evidence' in row:
        row['prefer_primary_evidence'] = bool(row['prefer_primary_evidence'])
    if row:
        for key in ('network_search', 'local_literature'):
            if key in row:
                row[key] = bool(row[key])
    return row


def create_task(project_id, conversation_id, query, source):
    with connect_database() as db:
        cur = db.execute("INSERT INTO tasks(project_id,conversation_id,query,source,status,stage) VALUES (?,?,?,?, 'pending','pending')", (project_id,conversation_id,query,source))
        db.commit()
        return cur.lastrowid


def get_task(task_id):
    with connect_database() as db:
        return _task(_one(db, '''SELECT t.*, c.total_tokens AS conversation_total_tokens
            FROM tasks t LEFT JOIN conversations c ON c.id=t.conversation_id
            WHERE t.id=?''', (task_id,)))


def add_conversation_tokens(run_id, total):
    with connect_database() as db:
        db.execute('''UPDATE conversations SET total_tokens=COALESCE(total_tokens, 0)+?
            WHERE id=(SELECT conversation_id FROM tasks WHERE id=? AND kind='chat' AND status='running')''',
                   (total, run_id))
        db.commit()


def add_visualization_tokens(report_id, total):
    with connect_database() as db:
        db.execute('UPDATE conversations SET total_tokens=COALESCE(total_tokens, 0)+? WHERE id=(SELECT conversation_id FROM reports WHERE id=?)', (total, report_id))
        db.commit()


def record_research_event(run_id, kind, data):
    with connect_database() as db:
        db.execute('''INSERT INTO research_events(run_id, kind, data)
            SELECT id, ?, ? FROM tasks WHERE id=? AND kind='chat' AND status='running' ''',
                   (kind, json.dumps(data, ensure_ascii=False, separators=(',', ':')), run_id))
        db.commit()


def research_event_batch(run_id, after):
    with connect_database() as db:
        # Read status and events from the same snapshot so a final event cannot
        # be missed if the worker commits completion while an API reader polls.
        db.execute('BEGIN')
        task = _one(db, 'SELECT status FROM tasks WHERE id=?', (run_id,))
        rows = _all(db, '''SELECT id, kind, data FROM research_events
            WHERE run_id=? AND id>? ORDER BY id LIMIT 100''', (run_id, after)) if task else []
        return (task['status'] if task else None), [
            {**row, 'data': json.loads(row['data'])} for row in rows
        ]


RESEARCH_DETAIL_PAGE_SIZE = 100
_RESEARCH_DETAIL_BYTE_LIMIT = 2 * 1024 * 1024


def record_research_detail(run_id, metadata, value):
    content = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8', errors='replace')
    truncated = len(content) > _RESEARCH_DETAIL_BYTE_LIMIT
    with connect_database() as db:
        db.execute('''INSERT INTO research_details(run_id, metadata, content, truncated)
            SELECT id, ?, ?, ? FROM tasks WHERE id=? AND kind='chat' AND status='running'
            AND project_id NOT IN (SELECT project_id FROM benchmark_runs)''',
                   (json.dumps(metadata, ensure_ascii=True), content[:_RESEARCH_DETAIL_BYTE_LIMIT].decode('utf-8', errors='ignore'), truncated, run_id))
        db.commit()


def research_detail_batch(run_id, after):
    with connect_database() as db:
        db.execute('BEGIN')
        task = _one(db, '''SELECT status FROM tasks WHERE id=? AND kind='chat'
            AND project_id NOT IN (SELECT project_id FROM benchmark_runs)''', (run_id,))
        if task is None:
            return None
        rows = _all(db, '''SELECT id, metadata FROM research_details
            WHERE run_id=? AND id>? ORDER BY id LIMIT ?''', (run_id, after, RESEARCH_DETAIL_PAGE_SIZE))
        return {
            'status': task['status'],
            'entries': [{'id': row['id'], **json.loads(row['metadata'])} for row in rows],
            'has_more': len(rows) == RESEARCH_DETAIL_PAGE_SIZE,
        }


def get_research_detail(run_id, detail_id):
    with connect_database() as db:
        row = _one(db, '''SELECT d.content, d.truncated FROM research_details d
            JOIN tasks t ON t.id=d.run_id WHERE d.run_id=? AND d.id=?
            AND t.project_id NOT IN (SELECT project_id FROM benchmark_runs)''', (run_id, detail_id))
        if row is None:
            return None
        truncated = bool(row['truncated'])
        return {'truncated': truncated, 'value': row['content'] if truncated else json.loads(row['content'])}


def list_tasks(project_id, conversation_id=None):
    with connect_database() as db:
        if conversation_id is None:
            rows = _all(db, 'SELECT * FROM tasks WHERE project_id=? ORDER BY id DESC LIMIT 20', (project_id,))
        else:
            rows = _all(db, '''SELECT t.*, c.total_tokens AS conversation_total_tokens
                FROM tasks t JOIN conversations c ON c.id=t.conversation_id
                WHERE t.project_id=? AND t.conversation_id=? ORDER BY t.id DESC LIMIT 20''',
                        (project_id, conversation_id))
        return [_task(row) for row in rows]


def retry_task(task_id):
    task = get_task(task_id)
    if task is None or task['status'] not in ('failed', 'interrupted'):
        return None

    with connect_database() as db:
        cur = db.execute("INSERT INTO tasks(project_id,conversation_id,query,source,status,stage,kind,origin_run_id,collection_id,paper_ids,research_mode,research_depth,prefer_primary_evidence,relevance_filter) VALUES (?,?,?,?,'pending','pending',?,?,?,?,?,?,?,?)", (task['project_id'],task['conversation_id'],task['query'],task['source'],task['kind'],task.get('origin_run_id') or task_id,task.get('collection_id'),json.dumps(task['paper_ids']) if task.get('paper_ids') is not None else None,task.get('research_mode') or 'auto',task.get('research_depth') or 'standard',int(task.get('prefer_primary_evidence', True)),task.get('relevance_filter') or 'standard'))
        db.execute('UPDATE tasks SET model_name=?,reasoning_effort=?,report_source_id=? WHERE id=?', (task.get('model_name'),task.get('reasoning_effort'),task.get('report_source_id'),cur.lastrowid))
        db.execute('UPDATE tasks SET network_search=?,local_literature=?,report_format=? WHERE id=?', (task['network_search'], task['local_literature'], task.get('report_format') or 'academic', cur.lastrowid))
        db.commit()
        return get_task(cur.lastrowid)


def regenerate_chat_task(task_id, model_name):
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        task = _task(_one(db, 'SELECT * FROM tasks WHERE id=?', (task_id,)))
        if not task or task['kind'] != 'chat' or task['status'] not in ('succeeded', 'failed', 'interrupted'):
            return None
        if _one(db, "SELECT id FROM tasks WHERE conversation_id=? AND status IN ('pending','running')", (task['conversation_id'],)):
            raise ValueError('当前对话仍有任务正在处理，请等待完成后重新回答')
        cur = db.execute('''INSERT INTO tasks
            (project_id,conversation_id,query,source,status,stage,kind,origin_run_id,
             collection_id,paper_ids,research_mode,research_depth,prefer_primary_evidence,
             relevance_filter,model_name,reasoning_effort)
            VALUES (?,?,?,?,'pending','pending','chat',?,?,?,?,?,?,?,?,?)''',
            (task['project_id'], task['conversation_id'], task['query'], task['source'],
             task.get('origin_run_id') or task_id, task.get('collection_id'),
             json.dumps(task['paper_ids']) if task.get('paper_ids') is not None else None,
             task.get('research_mode') or 'auto', task.get('research_depth') or 'standard',
             int(task.get('prefer_primary_evidence', True)), task.get('relevance_filter') or 'standard',
             model_name, task.get('reasoning_effort')))
        db.execute('UPDATE tasks SET network_search=?,local_literature=?,report_format=? WHERE id=?', (task['network_search'], task['local_literature'], task.get('report_format') or 'academic', cur.lastrowid))
        result = _task(_one(db, 'SELECT * FROM tasks WHERE id=?', (cur.lastrowid,)))
        db.commit()
        return result


def claim_task(benchmark_task_id=None):
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        if benchmark_task_id is None:
            task = _one(db, """SELECT t.* FROM tasks t JOIN projects p ON p.id=t.project_id
                WHERE t.status='pending' AND p.id NOT IN (SELECT project_id FROM benchmark_runs) ORDER BY t.id LIMIT 1""")
        else:
            task = _one(db, """SELECT t.* FROM tasks t JOIN projects p ON p.id=t.project_id
                WHERE t.status='pending' AND p.id IN (SELECT project_id FROM benchmark_runs) AND t.id=?""", (benchmark_task_id,))
        if task:
            db.execute("UPDATE tasks SET status='running',stage='searching' WHERE id=?", (task['id'],))
            task['status'], task['stage'] = 'running', 'searching'
        db.commit()
        return _task(task)


def finish_task(task_id, result):
    with connect_database() as db:
        db.execute("UPDATE tasks SET status='succeeded',stage='completed',result=?,error=NULL WHERE id=?", (json.dumps(result, ensure_ascii=False),task_id))
        db.commit()


def fail_task(task_id, error, event=None):
    with connect_database() as db:
        if event is not None:
            db.execute("""INSERT INTO research_events(run_id, kind, data)
                SELECT id, 'task.failed', ? FROM tasks WHERE id=? AND kind='chat' AND status='running'
                AND NOT EXISTS (SELECT 1 FROM research_events WHERE run_id=tasks.id AND kind='task.failed')""",
                (json.dumps(event, ensure_ascii=False, separators=(',', ':')), task_id))
        db.execute("UPDATE tasks SET status='failed',stage='failed',error=? WHERE id=?", (str(error),task_id))
        db.commit()


def interrupt_running_tasks():
    with connect_database() as db:
        db.execute("UPDATE tasks SET status='interrupted',stage='interrupted',error='Worker 重启，任务已中断' WHERE status='running'")
        db.execute("UPDATE report_visualizations SET status='interrupted' WHERE status='running'")
        db.commit()


def create_question(project_id, conversation_id, question, source, collection_id=None, model_name=None, reasoning_effort=None, research_mode='auto', research_depth='standard', prefer_primary_evidence=True, relevance_filter='standard', network_search=True, local_literature=True, report_format='academic'):
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        if not _one(db, 'SELECT id FROM projects WHERE id=? AND id NOT IN (SELECT project_id FROM benchmark_runs)', (project_id,)):
            return None
        result = insert_question(db, project_id, conversation_id, question, source, collection_id, model_name, reasoning_effort, research_mode, research_depth, prefer_primary_evidence, relevance_filter, network_search, local_literature, report_format)
        db.commit()
        return result


def insert_question(db, project_id, conversation_id, question, source, collection_id=None, model_name=None, reasoning_effort=None, research_mode='auto', research_depth='standard', prefer_primary_evidence=True, relevance_filter='standard', network_search=True, local_literature=True, report_format='academic'):
    paper_ids = None
    if source == 'collection':
        if not _one(db, 'SELECT id FROM collections WHERE id=? AND project_id=?', (collection_id,project_id)):
            return None
        paper_ids = [r['paper_id'] for r in _all(db, 'SELECT paper_id FROM collection_papers WHERE collection_id=? ORDER BY paper_id', (collection_id,))]
    if conversation_id is None:
        conversation_id = db.execute('INSERT INTO conversations(project_id,title) VALUES (?,?)', (project_id,question[:80])).lastrowid
    elif not _one(db, 'SELECT id FROM conversations WHERE id=? AND project_id=?', (conversation_id,project_id)):
        return None
    run_id = db.execute("INSERT INTO tasks(project_id,conversation_id,query,source,status,stage,kind,collection_id,paper_ids,research_mode,research_depth,prefer_primary_evidence,relevance_filter) VALUES (?,?,?,?, 'pending','pending','chat',?,?,?,?,?,?)", (project_id,conversation_id,question,source,collection_id,json.dumps(paper_ids) if paper_ids is not None else None,research_mode,research_depth,int(prefer_primary_evidence),relevance_filter)).lastrowid
    db.execute('UPDATE tasks SET model_name=?,reasoning_effort=? WHERE id=?', (model_name, reasoning_effort, run_id))
    db.execute('UPDATE tasks SET network_search=?,local_literature=?,report_format=? WHERE id=?', (network_search, local_literature, report_format, run_id))
    db.execute("INSERT INTO messages(conversation_id,role,content,run_id) VALUES (?,'user',?,?)", (conversation_id,question,run_id))
    return {'run_id':run_id,'conversation_id':conversation_id}


def list_messages(conversation_id):
    with connect_database() as db:
        if not _one(db, 'SELECT id FROM conversations WHERE id=? AND project_id NOT IN (SELECT project_id FROM benchmark_runs)', (conversation_id,)):
            return None
        rows = _all(db, 'SELECT * FROM messages WHERE conversation_id=? ORDER BY id', (conversation_id,))
        for row in rows:
            row['metadata'] = json.loads(row['metadata']) if row['metadata'] else None
        return rows


def record_subtask(task_id, note):
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        row = _one(db, "SELECT subtasks FROM tasks WHERE id=? AND kind='chat' AND status='running'", (task_id,))
        if row:
            notes = json.loads(row['subtasks'] or '[]')
            if not any(item.get('index') == note['index'] for item in notes):
                notes.append(note)
                notes.sort(key=lambda item: item['index'])
                db.execute('UPDATE tasks SET subtasks=? WHERE id=?', (json.dumps(notes, ensure_ascii=False), task_id))
        db.commit()


def update_stage(task_id, stage):
    logging.getLogger('tufa.worker').info('task_stage run_id=%s stage=%s', task_id, stage)
    with connect_database() as db:
        db.execute("UPDATE tasks SET stage=? WHERE id=? AND status='running'", (stage,task_id)); db.commit()


def task_history(task_id):
    with connect_database() as db:
        task = _one(db, 'SELECT * FROM tasks WHERE id=?', (task_id,))
        boundary = task.get('origin_run_id') or task_id
        rows = _all(db, '''SELECT role,content FROM messages WHERE conversation_id=? AND run_id<=?
            AND (run_id<>? OR role='user') ORDER BY id DESC LIMIT 40''',
            (task['conversation_id'], boundary, boundary))
        return list(reversed(rows))


def finish_chat_task(task_id, content, evidence, *, visualization=None, snapshot=None, report_model=None):
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        task = _one(db, "SELECT * FROM tasks WHERE id=? AND kind='chat' AND status='running'", (task_id,))
        if not task:
            raise ValueError('任务不在运行中')
        if task['source'] == 'collection':
            allowed = set(json.loads(task['paper_ids']))
            if any(e.get('paper_id') not in allowed for e in evidence):
                raise ValueError('证据不属于所选收藏夹')
        encoded = json.dumps(evidence, ensure_ascii=False)
        report_id = db.execute('INSERT INTO reports(project_id,conversation_id,run_id,content,evidence) VALUES (?,?,?,?,?)', (task['project_id'],task['conversation_id'],task_id,content,encoded)).lastrowid
        if visualization is not None:
            db.execute('INSERT INTO report_visualizations(report_id,status,figures) VALUES (?,?,?)', (report_id, visualization['status'], json.dumps(visualization['figures'],ensure_ascii=False)))
        source_id = task['report_source_id']
        if snapshot:
            db.execute('INSERT INTO reporter_snapshots(report_id,snapshot) VALUES (?,?)', (report_id, json.dumps(snapshot, ensure_ascii=False)))
        metadata = {'report_id':report_id,'evidence':evidence, 'can_regenerate_report': bool(snapshot or source_id)}
        if snapshot or source_id:
            metadata.update(report_format=task['report_format'], report_model=report_model)
        if source_id:
            original = _one(db, 'SELECT snapshot FROM reporter_snapshots WHERE report_id=?', (source_id,))
            metadata.update(report_source_id=source_id, report_original_model=json.loads(original['snapshot'])['model'])
        db.execute("INSERT INTO messages(conversation_id,role,content,run_id,metadata) VALUES (?,'assistant',?,?,?)", (task['conversation_id'],content,task_id,json.dumps(metadata,ensure_ascii=False)))
        result = {'report_id':report_id,'content':content,'evidence':evidence}
        db.execute("UPDATE tasks SET status='succeeded',stage='completed',result=?,error=NULL WHERE id=?", (json.dumps(result,ensure_ascii=False),task_id))
        db.commit()
        return result


def get_report(report_id):
    with connect_database() as db:
        report = _one(db, 'SELECT * FROM reports WHERE id=?', (report_id,))
        if report: report['evidence'] = json.loads(report['evidence'])
        return report


def get_visualization(report_id):
    with connect_database() as db:
        if not _one(db, 'SELECT id FROM reports WHERE id=?', (report_id,)):
            return None
        row = _one(db, 'SELECT status,figures FROM report_visualizations WHERE report_id=?', (report_id,))
        return {'version': 1, 'status': row['status'] if row else 'unavailable', 'figures': json.loads(row['figures']) if row and row['status'] == 'ready' else []}


def retry_visualization(report_id):
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        if not _one(db, 'SELECT id FROM reports WHERE id=?', (report_id,)):
            return None
        row = _one(db, 'SELECT status FROM report_visualizations WHERE report_id=?', (report_id,))
        if not row or row['status'] in ('ready', 'empty'):
            return False
        if row['status'] in ('failed', 'interrupted'):
            db.execute("UPDATE report_visualizations SET status='pending', figures='[]', attempt=attempt+1 WHERE report_id=?", (report_id,))
            row['status'] = 'pending'
        db.commit()
        return {'version': 1, 'status': row['status'], 'figures': []}


def claim_visualization():
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        row = _one(db, "SELECT v.report_id,v.attempt,r.content,r.run_id,t.model_name,t.reasoning_effort FROM report_visualizations v JOIN reports r ON r.id=v.report_id JOIN tasks t ON t.id=r.run_id WHERE v.status='pending' ORDER BY v.rowid LIMIT 1")
        if row:
            db.execute("UPDATE report_visualizations SET status='running' WHERE report_id=? AND attempt=?", (row['report_id'], row['attempt']))
        db.commit()
        return row


def finish_visualization(report_id, attempt, result):
    with connect_database() as db:
        db.execute("UPDATE report_visualizations SET status=?,figures=? WHERE report_id=? AND attempt=? AND status='running'", (result['status'], json.dumps(result['figures'],ensure_ascii=False), report_id, attempt))
        db.commit()


def project_evidence(project_id, paper_ids=None):
    with connect_database() as db:
        papers = _all(db, 'SELECT p.* FROM papers p JOIN project_papers pp ON pp.paper_id=p.id WHERE pp.project_id=?', (project_id,))
        if paper_ids is not None:
            papers = [p for p in papers if p['id'] in set(paper_ids)]
        for p in papers:
            p['authors'] = json.loads(p['authors'])
            p['versions'] = _all(db, 'SELECT id, paper_id, path, filename, text_status, pages_indexed FROM paper_versions WHERE paper_id=? ORDER BY id DESC', (p['id'],))
        return papers


def search_project(project_id, query):
    pattern = '%' + query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_') + '%'
    with connect_database() as db:
        conversations = _all(db, "SELECT DISTINCT c.* FROM conversations c LEFT JOIN messages m ON m.conversation_id=c.id WHERE c.project_id=? AND (c.title LIKE ? ESCAPE '\\' OR m.content LIKE ? ESCAPE '\\') ORDER BY c.id DESC", (project_id,pattern,pattern))
        papers = _all(db, "SELECT DISTINCT p.* FROM papers p JOIN project_papers pp ON pp.paper_id=p.id LEFT JOIN paper_fts f ON f.rowid=p.id WHERE pp.project_id=? AND (p.title LIKE ? ESCAPE '\\' OR p.abstract LIKE ? ESCAPE '\\' OR f.full_text LIKE ? ESCAPE '\\') ORDER BY p.id DESC LIMIT 30", (project_id,pattern,pattern,pattern))
        return {'conversations':conversations[:30],'papers':[_paper(db,p) for p in papers]}


def collections(project_id):
    with connect_database() as db:
        return _all(db, 'SELECT * FROM collections WHERE project_id=? ORDER BY id', (project_id,))


def create_collection(project_id, name):
    with connect_database() as db:
        cur = db.execute('INSERT INTO collections(project_id,name) VALUES (?,?)', (project_id,name)); db.commit()
        return {'id':cur.lastrowid,'project_id':project_id,'name':name}


def delete_collection(project_id, collection_id):
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        if not _one(db, 'SELECT id FROM collections WHERE id=? AND project_id=?', (collection_id,project_id)):
            return False
        db.execute('DELETE FROM collection_papers WHERE collection_id=?', (collection_id,))
        db.execute('DELETE FROM collections WHERE id=?', (collection_id,))
        db.commit()
        return True


def collection_papers(project_id, collection_id):
    with connect_database() as db:
        if not _one(db, 'SELECT id FROM collections WHERE id=? AND project_id=?', (collection_id,project_id)): return None
        return [_paper(db,p) for p in _all(db, 'SELECT p.* FROM papers p JOIN collection_papers cp ON cp.paper_id=p.id WHERE cp.collection_id=? ORDER BY p.id', (collection_id,))]


def collection_add_existing(project_id, collection_id, paper_id):
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        if not _one(db, 'SELECT id FROM collections WHERE id=? AND project_id=?', (collection_id,project_id)) or not _one(db,'SELECT paper_id FROM project_papers WHERE project_id=? AND paper_id=?',(project_id,paper_id)): return None
        db.execute('INSERT OR IGNORE INTO collection_papers VALUES (?,?)',(collection_id,paper_id)); db.commit()
        return _paper(db,_one(db,'SELECT * FROM papers WHERE id=?',(paper_id,)))


def collection_remove(project_id, collection_id, paper_id):
    with connect_database() as db:
        cur=db.execute('DELETE FROM collection_papers WHERE collection_id IN (SELECT id FROM collections WHERE id=? AND project_id=?) AND paper_id=?',(collection_id,project_id,paper_id)); db.commit(); return bool(cur.rowcount)


def version_pages(version_id):
    with connect_database() as db:
        return _all(db, 'SELECT page,text FROM paper_pages WHERE version_id=? ORDER BY page', (version_id,))


def index_version_pages(version_id, pages):
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        row = _one(db, 'SELECT pages_indexed FROM paper_versions WHERE id=?', (version_id,))
        if row and not row['pages_indexed']:
            db.executemany('INSERT INTO paper_pages(version_id,page,text) VALUES (?,?,?)', ((version_id, n, text) for n, text in enumerate(pages, 1)))
            db.execute('UPDATE paper_versions SET pages_indexed=1 WHERE id=?', (version_id,))
        db.commit()


def get_report_snapshot(report_id):
    with connect_database() as db:
        row = _one(db, 'SELECT snapshot FROM reporter_snapshots WHERE report_id=?', (report_id,))
        return json.loads(row['snapshot']) if row else None


def regenerate_report_task(report_id, report_format=None, model_name=None):
    with connect_database() as db:
        db.execute('BEGIN IMMEDIATE')
        report = _one(db, """SELECT r.*, t.report_source_id, t.report_format, t.source, t.query,
                          t.reasoning_effort, t.paper_ids, t.collection_id
                          FROM reports r JOIN tasks t ON t.id=r.run_id
                          WHERE r.id=? AND r.project_id NOT IN (SELECT project_id FROM benchmark_runs)""", (report_id,))
        if not report:
            return None
        source_id = report['report_source_id'] or report_id
        saved = _one(db, 'SELECT snapshot FROM reporter_snapshots WHERE report_id=?', (source_id,))
        if not saved:
            raise ValueError('报告没有可用于重新生成的快照')
        if _one(db, "SELECT id FROM tasks WHERE conversation_id=? AND status IN ('pending','running')", (report['conversation_id'],)):
            raise ValueError('当前对话仍有任务正在处理，请等待完成后重新生成')
        snapshot = json.loads(saved['snapshot'])
        cur = db.execute("""INSERT INTO tasks(project_id,conversation_id,query,source,status,stage,kind,
                         report_source_id,report_format,model_name,reasoning_effort,paper_ids,collection_id)
                         VALUES (?,?,?,?,'pending','pending','chat',?,?,?,?,?,?)""",
                         (report['project_id'], report['conversation_id'], report['query'], report['source'], source_id,
                          report_format or report['report_format'], model_name or snapshot['model'], report['reasoning_effort'],
                          report['paper_ids'], report['collection_id']))
        result = _task(_one(db, 'SELECT * FROM tasks WHERE id=?', (cur.lastrowid,)))
        db.commit()
        return result
