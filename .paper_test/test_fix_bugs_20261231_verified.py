#!/usr/bin/env python3
"""Regression checks for independently confirmed findings from 2026-12-30."""
import io
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import paper_refine_pipeline as p


def test_ooxml_directory():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('word/media/', b'')
        z.writestr('word/media/unsupported.bin', b'private metadata')
        z.writestr('word/media/nonempty/', b'private metadata')
    result, notes = p._sanitize_ooxml_bytes(buf.getvalue())
    with zipfile.ZipFile(io.BytesIO(result)) as z:
        assert z.getinfo('word/media/').is_dir()
        assert z.read('word/media/unsupported.bin') == b''
        assert z.read('word/media/nonempty/') == b''
    assert not any("'word/media/'" in note for note in notes), notes
    assert any('unsupported.bin' in note for note in notes), notes


from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch


def revision_pair(field, *, invalid_label=False):
    sheets = []
    for target in field:
        labels = {f'v{i}': v for i, v in enumerate(field) if v != target}
        comparisons = [{'opponent_label': label, 'score': 1} for label in labels]
        if invalid_label and target == 'a2r':
            comparisons.append({'opponent_label': 'unknown', 'score': 1})
        sheets.append(dict(id=target, status='done', target_id=target, judge_index=1,
                           label_map=labels, scores={'comparisons': comparisons}))
    ctx = SimpleNamespace(cfg={}, runs=lambda **kw: sheets)
    output = io.StringIO()
    with (patch.object(p, 'write_audit_policy', return_value='on-with-both-judged'),
          patch.object(p, 'round_counts', return_value=(0, 1)),
          patch.object(p, 'round_judges', return_value=1),
          patch.object(p, 'judge_selection', return_value=[]),
          patch.object(p, 'vs_original_rule_of', return_value='median'),
          patch.object(p, 'recorded_version_digest', side_effect=lambda c, r, v: 'orig' if v == 'a1' else v),
          patch.object(p, 'caption_info_for', return_value={}),
          patch.object(p, 'placeholder_info_for', return_value={'count': 0}),
          patch.object(p, 'record_audit_pair_panel', side_effect=lambda c, r, key, pre, post, agg, **kw: agg),
          redirect_stdout(output)):
        panels = p.materialize_revision_pair_panels(ctx, 1, {}, [{'id': v} for v in field])
    return panels['revision_a2'], output.getvalue()


def test_revision_pair_baseline():
    agg, output = revision_pair(['orig', 'a2', 'a2r', 'i1'])
    assert agg['base_rep'] == 'a2', (agg['base_rep'], output)
    assert 'base cannot compete' not in output, output


def test_revision_pair_projection():
    agg, _ = revision_pair(['orig', 'a2', 'a2r', 'i1'], invalid_label=True)
    unresolved = agg['diagnostics']['unresolved']
    assert len(unresolved) == 1 and 'unknown' in unresolved[0], unresolved
    assert all(s['complete'] for s in agg['stats'].values()), agg['stats']


def test_revision_pair_judge_flag():
    msg = p.single_judge_resolution_gap([1], True)
    assert 'revision pre/post pair reuses the `--judges` sessions' in msg, msg
    assert '`--post-repair-judge` controls the champion repair panel' in msg, msg


def test_champion_method_repaired_arm():
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        ctx = p.Ctx(Path(tmp))
        ctx.cfg = {'rounds': 1, 'judges': 1, 'rewrites': 0, 'revises': 1, 'source': 'fixture'}
        ctx.state = {'rounds': {}, 'runs': {}, 'pinned': [], 'config': ctx.cfg}
        agg, _ = revision_pair(['orig', 'a2', 'a2r', 'i1'])
        sel = {'ranking': [{'id': 'a2r', 'rep': 'a2r'}, {'id': 'a2', 'rep': 'a2'}]}
        rd = {'round': 1, 'stored': {'champion': 'a2r', 'plan': {}},
              'pin': {'digest': 'd'*64}, 'agg': agg, 'sel': sel, 'mismatch': False}
        with patch.object(p, 'candidate_tiebreak_inputs', return_value=(0, 0, 0)):
            report = p.build_decision_report(ctx, [rd], {'pristine_ok': True, 'pristine_detail': 'ok',
                'pinned_errors': [], 'recovery': []}, [], rd)
    method = next(line for line in report.splitlines() if line.startswith('**Champion.**'))
    assert 'verified repaired' in method and '`a2r`' in method, method


def test_verification_warning_groups():
    import inspect
    rows = [{'id': f'RP-{i}', 'kind': 'unresolved'} for i in range(5)]
    groups = p.repair_verify_reason_lines(rows, [])
    assert len(groups) == 1 and '5 unresolved defect(s)' in groups[0], groups
    assert 'post-repair verification warning group(s)' in inspect.getsource(p._cmd_decide_locked)


def repair_refresh(sources, edited=None, pdf='main.pdf', removed=()):
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        before, after = Path(tmp) / 'before', Path(tmp) / 'after'
        for root in (before, after):
            root.mkdir()
            for name, content in sources.items():
                if root == after and name in removed:
                    continue
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content + (' edited' if root == after and name == edited else ''))
            (root / pdf).write_bytes(b'old PDF')
        calls = []
        with patch.object(p, '_refresh_repair_pdf', side_effect=lambda root, src, dst: calls.append((src.name, dst.name)) or ''):
            output = p.reconcile_derived_outputs_after_token(after, before, [], rebuild_pdfs=True)
        return calls, output, (after / pdf).exists()


def test_non_tex_compile_inputs():
    for command, name in [(r'\addbibresource{refs.bib}', 'refs.bib'),
                          (r'\usepackage{local}', 'local.sty'),
                          (r'\input{part.txt}', 'part.txt'),
                          (r'\includegraphics{figure.png}', 'figure.png')]:
        calls, output, _ = repair_refresh({'main.tex': r'\documentclass{article}' + '\n' + command, name: 'old'}, edited=name)
        assert calls == [('main.tex', 'main.pdf')] and not output['errors'], (name, calls, output)


def test_nonexecuted_tex_includes():
    for command in [r'\verb|\input{part.tex}|', r'\iffalse\input{part.tex}\fi']:
        calls, output, exists = repair_refresh({'main.tex': r'\documentclass{article}' + '\n' + command, 'part.tex': 'old'}, edited='part.tex')
        assert not calls and not output['errors'] and exists, (command, calls, output)
    calls, output, _ = repair_refresh({'main.tex': r'\documentclass{article}\iffalse x\else\input{part.tex}\fi', 'part.tex': 'old'}, edited='part.tex')
    assert calls == [('main.tex', 'main.pdf')], (calls, output)


def test_same_stem_tex_roots():
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        sources = {'main.ltx': r'\documentclass{article}',
                   'main.tex': r'\documentclass{article}\input{part}', 'part.tex': 'old'}
        for name, body in sources.items():
            (root / name).write_text(body)
        affected = p._repair_tex_include_families(root, sources, {'part'})
        assert 'main' in affected, affected
        affected = p._repair_tex_include_families(root, sources, {'part.tex'}, compile_inputs=True)
        assert 'main.tex' in affected and 'main.ltx' not in affected, affected


def test_collision_resolved_word_pdf():
    sources = {'main.tex': r'\documentclass{article}', 'main.docx': 'old'}
    calls, output, _ = repair_refresh(sources, edited='main.docx', pdf='main-docx.pdf')
    assert calls == [('main.docx', 'main-docx.pdf')], (calls, output)
    calls, output, _ = repair_refresh({**sources, 'main-docx.docx': 'different'}, edited='main.docx', pdf='main-docx-2.pdf')
    assert calls == [('main.docx', 'main-docx-2.pdf')], (calls, output)


def test_pdf_lost_or_reassigned_owner():
    calls, output, exists = repair_refresh({'main.tex': r'\documentclass{article}'}, removed=['main.tex'])
    assert not calls and not exists and output['removed'] == ['main.pdf'], (calls, output, exists)
    calls, output, exists = repair_refresh({'main.tex': r'\documentclass{article}', 'main.docx': 'old'}, removed=['main.tex'])
    assert calls == [('main.docx', 'main.pdf')] and exists, (calls, output, exists)
    calls, output, exists = repair_refresh({}, pdf='artwork.pdf')
    assert not calls and exists and not output['removed'], (calls, output, exists)


def test_stale_output_unlink_failure():
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        before, after = Path(tmp)/'before', Path(tmp)/'after'
        for root, data in [(before, 'old'), (after, 'edited')]:
            root.mkdir()
            (root/'m.bib').write_text(data)
            (root/'m.bbl').write_text('old')
        with patch.object(Path, 'unlink', side_effect=PermissionError('fixture refusal')):
            result = p.reconcile_derived_outputs_after_token(after, before, [])
        assert (after/'m.bbl').exists() and any('m.bbl' in e for e in result['errors']), result


def test_malformed_verify_rows():
    import json
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        sb = Path(tmp)
        for area in (p.REPAIR_POST_DIR, 'base', 'revision_audit'):
            (sb / area).mkdir()
        (sb / p.REPAIR_POST_DIR / 'main.tex').write_text('accepted')
        rec = {'id': 'v', 'kind': 'repair_verify', 'inputs_manifest': {
            area: p.hash_manifest(sb/area) for area in (p.REPAIR_POST_DIR, 'base', 'revision_audit')}}
        ctx = SimpleNamespace(sandbox_of=lambda _: sb)
        for data in [{'rows': [17], 'blocked': []}, {'rows': [], 'blocked': [17]},
                     {'rows': [{'id': 'RP-1'}], 'blocked': []}]:
            (sb/'AUDIT.json').write_text(json.dumps(data))
            ok, errors, _, _ = p.postcheck_repair_verify(ctx, rec)
            assert not ok and errors, (data, rec['repair_verify'])
        row = {'id': 'RP-1', 'kind': 'unresolved', 'file': 'main.tex', 'location': 'p1',
               'wrong': 'old', 'correct': 'new', 'basis': 'plan', 'evidence': 'observed'}
        (sb/'AUDIT.json').write_text(json.dumps({'rows': [row], 'blocked': ['author must provide data', {'prerequisite': 'obtain original data'}]}))
        ok, errors, warnings, _ = p.postcheck_repair_verify(ctx, rec)
        assert ok and not errors and warnings, (errors, warnings)


def test_retry_verdict_bound_to_plan():
    import json
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        verify = {'id': 'v', 'repair_verify': {'rows': 1}, 'inputs_manifest': {}}
        repair = {'id': 'r'}
        ctx = SimpleNamespace(sandbox_of=lambda rec: root / rec['id'])
        plan = {'id': 'RP-001', 'file': 'main.tex', 'location': 'p1', 'wrong': 'old',
                'correct': 'new', 'basis': 'plan', 'edit': 'replace old', 'evidence': 'observed'}
        for rec in (verify, repair):
            sb = ctx.sandbox_of(rec)
            pkg = sb / p.REPAIR_POST_DIR
            pkg.mkdir(parents=True)
            (pkg/'main-0x0123456789ab.tex').write_text(r'\documentclass{article}')
            (pkg/'main-0x0123456789ab.pdf').write_text('render')
            (pkg/'other.tex').write_text('unrelated')
            (pkg/'REPAIR_LEDGER.json').write_text(json.dumps({'rows': [{**plan, 'verdict': 'confirmed'}]}))
            (sb/'revision_audit').mkdir()
            (sb/'revision_audit'/'REPAIR_PLAN.json').write_text(json.dumps({'rows': [plan]}))
        sb = ctx.sandbox_of(verify)
        verify['inputs_manifest'] = {area: p.hash_manifest(sb/area) for area in (p.REPAIR_POST_DIR, 'revision_audit')}
        for name, wanted in [('missing.docx', False), ('other.tex', False), ('main.tex', True), ('main-0x0123456789ab.tex', True), ('main.pdf', True)]:
            row = {**plan, 'kind': 'unresolved', 'file': name}
            (sb/'AUDIT.json').write_text(json.dumps({'rows': [row], 'blocked': []}))
            result = p._repair_verify_retry_errors(ctx, verify, repair)
            assert bool(result) == wanted, (name, result)


def test_verification_requires_input_baseline():
    import json
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        sb = Path(tmp)
        areas = (p.REPAIR_POST_DIR, 'base', 'revision_audit')
        for area in areas:
            (sb/area).mkdir()
            (sb/area/'input.txt').write_text('original')
        manifests = {area: p.hash_manifest(sb/area) for area in areas}
        (sb/'AUDIT.json').write_text(json.dumps({'rows': [], 'blocked': []}))
        ctx = SimpleNamespace(sandbox_of=lambda _: sb)
        rec = {'id': 'v', 'kind': 'repair_verify', 'inputs_manifest': manifests}
        assert p.postcheck_repair_verify(ctx, rec)[0]
        for absent in [None, {}, {k: v for k, v in manifests.items() if k != p.REPAIR_POST_DIR}]:
            rec['inputs_manifest'] = absent
            ok, errors, _, _ = p.postcheck_repair_verify(ctx, rec)
            assert not ok and errors, (absent, rec['repair_verify'])


def test_verbatim_closing_line_prose():
    text = '\n'.join([r'\begin{verbatim}', 'sample', r'\end{verbatim} visible tail'])
    visible = p._word_rules.latex_source_text(text)
    assert visible.splitlines() == ['', '', ' visible tail'], repr(visible)


def test_inline_tex_code_separator():
    words = p._word_rules
    assert words.latex_source_text(r'alpha\verb|x|beta') == 'alpha beta'
    assert words.latex_source_text(r'Before \verb|x| after') == 'Before  after'


def test_tex_color_declarations():
    strip = p._word_rules.strip_latex
    assert strip(r'\color{red}{Keep these words}') == 'Keep these words'
    assert strip(r'\pagecolor[rgb]{1,0,0}{Keep these words}') == 'Keep these words'
    assert strip(r'\definecolor{chosen}{rgb}{1,0,0}{Keep these words}') == 'Keep these words'


def test_tex_starred_citation():
    strip = p._word_rules.strip_latex
    assert strip(r'word \citep*{missingKey} suffix') == 'word suffix'
    assert strip(r'word \Citep*[see][p. 5]{a,b} suffix') == 'word suffix'


def test_tex_escaped_braces():
    words = p._word_rules
    stripped = words.strip_latex(r'See \{alpha\} now')
    assert stripped == 'See {alpha} now' and words.count_words(stripped) == 3, stripped
    assert words.strip_latex(r'one {two} three') == 'one two three'


def spreadsheet_converter():
    scripts = Path(__file__).resolve().parents[1] / 'paper-skills/paper-review/scripts'
    sys.path.insert(0, str(scripts))
    import convert_corpus
    return convert_corpus


def write_workbook(path, **parts):
    from openpyxl import Workbook
    raw = io.BytesIO()
    workbook = Workbook()
    workbook.active['A1'] = 7
    workbook.save(raw)
    with zipfile.ZipFile(raw) as source, zipfile.ZipFile(path, 'w') as target:
        for name in source.namelist():
            target.writestr(name, parts.pop(name, source.read(name)))
        for name, content in parts.items():
            target.writestr(name, content)


def test_incomplete_xlsx_status():
    from tempfile import TemporaryDirectory
    converter = spreadsheet_converter()
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/'book.xlsx'
        sheet = 'xl/worksheets/sheet1.xml'
        write_workbook(path, **{sheet: b'<worksheet><sheetData><row r="1"><c r="A1"><v>7</v></c></row>'})
        result = converter.convert_one(str(path), path.name)
        assert result['status'] == 'converted-partial' and '\n7' in result['text'], result
        write_workbook(path, **{sheet: b'<worksheet><sheetData><row r="1">'})
        result = converter.convert_one(str(path), path.name)
        assert result['status'] == 'failed', result
        write_workbook(path, **{sheet: b'<worksheet><sheetData/></worksheet>'})
        assert converter.convert_one(str(path), path.name)['status'].startswith('converted')


def test_utf16_xlsx_worksheet():
    from tempfile import TemporaryDirectory
    converter = spreadsheet_converter()
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/'book.xlsx'
        xml = '<?xml version="1.0" encoding="UTF-16"?><worksheet><sheetData><row r="1"><c r="A1"><v>7</v></c></row></sheetData></worksheet>'
        write_workbook(path, **{'xl/worksheets/sheet1.xml': xml.encode('utf-16')})
        result = converter.convert_one(str(path), path.name)
        assert result['status'] == 'converted' and '\n7' in result['text'], result
        write_workbook(path, **{'xl/worksheets/sheet1.xml': xml.replace('UTF-16', 'unsupported').encode()})
        result = converter.convert_one(str(path), path.name)
        assert result['status'] == 'failed' and any('encoding' in n for n in result['notes']), result


def test_xlsx_phonetic_annotations():
    converter = spreadsheet_converter()
    assert converter._xlsx_cell_value('t="inlineStr"', '<is><r><t>base</t></r><rPh sb="0" eb="4"><t>reading</t></rPh><r><t>text</t></r></is>', []) == 'basetext'
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, 'w') as z:
        z.writestr('xl/sharedStrings.xml', '<sst xmlns:x="urn:fixture"><si><x:r><x:t>base</x:t></x:r><x:rPh sb="0" eb="4"><x:t>reading</x:t></x:rPh><x:r><x:t>text</x:t></x:r></si></sst>')
    with zipfile.ZipFile(raw) as z:
        assert converter._xlsx_shared_strings(z) == ['basetext']


def test_xlsx_self_closing_string_cache():
    value = spreadsheet_converter()._xlsx_cell_value
    assert value('t="str"', '<f>A2</f><v/>', []) == ''
    assert value('t="str"', '<f>A2</f><v></v>', []) == ''
    assert value('', '<f>A2</f><v/>', []).startswith('[uncached formula')
    assert value('t="str"', '<f>A2</f>', []).startswith('[uncached formula')


def test_head_dump_bom():
    from tempfile import TemporaryDirectory
    import pairwise_scores as scores
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/'head.txt'
        block = 'member,opponent_id,credited,direction\nA,B,2,own\n'
        path.write_text('==> run/reports/round1_raw_scores.csv <==\n\ufeff' + block)
        cubes, notes = scores.collect([path], 'mean', False, True)
        assert cubes and notes['skipped_incomplete'] == 0, notes
        path.write_text('==> run/reports/round1_raw_scores.csv <==\n' + block)
        control, _ = scores.collect([path], 'mean', False, True)
        assert cubes["run"]["1"][("A", "B")].values == control["run"]["1"][("A", "B")].values == [2]


def test_document_role_path_scope():
    from tempfile import TemporaryDirectory
    declared = [{'path': 'submitted/main.docx', 'role': 'supplementary_information', 'submission': False}]
    try:
        assert p.configure_document_roles(declared)['installed']
        assert p.declared_document_role('submitted/main.docx') == ('supplementary_information', False)
        assert p.declared_document_role('internal/main.docx') == ()
        assert p.package_document_role('internal/main.docx') == 'main'
        assert p.package_document_role('submitted/main.docx') == 'supp'
        assert not p.is_non_manuscript_rel('internal/main.docx')
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ('submitted', 'submit-internal'):
                (root/folder).mkdir()
                (root/folder/'main.docx').write_text('fixture')
            assert p.prefix_submission_set(root)['files'] == ['submit-internal/main.docx']
    finally:
        p.configure_document_roles(None)


def test_role_map_windows_absolute_path():
    for path in [r'C:\work\paper.docx', 'D:/work/paper.docx', 'C:paper.docx']:
        mapping, errors = p.validate_document_items([{'path': path, 'role': 'main_manuscript'}])
        assert not mapping and errors, (path, mapping, errors)


def test_role_map_equivalent_paths():
    first = {'path': './submitted/./main.docx', 'role': 'main_manuscript'}
    second = {'path': 'submitted/main.docx', 'role': 'main_manuscript'}
    mapping, errors = p.validate_document_items([first, second])
    assert len(mapping) == 1 and not errors, (mapping, errors)
    _, errors = p.validate_document_items([first, {**second, 'role': 'cover_letter'}])
    assert errors, errors


def test_xlsx_chart_sheet_coverage():
    from tempfile import TemporaryDirectory
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    converter = spreadsheet_converter()
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/'chart.xlsx'
        wb = Workbook()
        data = wb.active
        data['A1'] = 7
        chart = BarChart()
        chart.add_data(Reference(data, min_col=1, min_row=1, max_row=1))
        wb.create_chartsheet('Chart').add_chart(chart)
        wb.save(path)
        result = converter.convert_one(str(path), path.name)
        assert result['status'] == 'converted' and '\n7' in result['text'], result
        assert any('Chart' in n and 'non-tabular' in n for n in result['notes']), result


def test_xlsx_cached_string_escapes():
    from tempfile import TemporaryDirectory
    converter = spreadsheet_converter()
    cell = '<f>A2</f><v>first_x000D_second</v>'
    assert converter._xlsx_cell_value('t="str"', cell, []) == 'first\rsecond'
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/'book.xlsx'
        xml = '<worksheet><sheetData><row r="1"><c r="A1" t="str">' + cell + '</c></row></sheetData></worksheet>'
        write_workbook(path, **{'xl/worksheets/sheet1.xml': xml})
        text, notes = converter.xlsx_to_text(str(path))
        assert 'first\\nsecond' in text and '_x000D_' not in text and len(text.splitlines()) == 4, (text, notes)


def test_refresh_before_package_validation():
    from tempfile import TemporaryDirectory
    from contextlib import ExitStack
    with TemporaryDirectory() as tmp:
        sb = Path(tmp)
        before, after = sb/'revised_prerepair', sb/p.REVISED_DIR
        for root, content in ((before, 'old'), (after, 'new')):
            root.mkdir()
            (root/'submit-main.tex').write_text(r'\documentclass{article}' + content)
            (root/'submit-main.pdf').write_bytes(b'old')
        (sb/'base').mkdir()
        ctx = SimpleNamespace(cfg={'format_fix': 'off'}, root=sb, sandbox_of=lambda _: sb, reports_dir=sb/'reports')
        rec = {'id': 'r1_a2r_repair', 'kind': 'revise', 'chain_stage': 'revision_repair', 'round': 1}
        seen = []
        def validate(c, r, pkg, inp, errs, warns):
            seen.append((pkg/'submit-main.pdf').read_bytes())
            if seen[-1] == b'bad refreshed PDF':
                errs.append('fixture: invalid refreshed PDF')
        def refresh(root, src, pdf):
            pdf.write_bytes(b'bad refreshed PDF')
            return ''
        overrides = {'ensure_handoff_readme': lambda *a, **k: {},
            'strip_stage_non_shippable': lambda *a, **k: {}, 'format_fix_hold_internal_readme_notes': lambda *a, **k: None,
            'strip_dangling_references_in_dir': lambda *a, **k: {}, 'zotero_field_continuity_check': lambda *a, **k: {},
            'backfill_missing_files': lambda *a, **k: {}, 'restrip_after_backfill': lambda *a, **k: None,
            'non_submitted_reference_rows': lambda *a, **k: [], '_refresh_repair_pdf': refresh,
            '_validate_package_for_format_fix': validate, '_after_evidence_gate_for_format_fix': lambda *a, **k: None}
        with ExitStack() as stack:
            for name, fn in overrides.items():
                stack.enter_context(patch.object(p, name, side_effect=fn))
            errs, warns = [], []
            p._format_fix_stage_package(ctx, rec, after, warns, errs)
        assert seen == [b'bad refreshed PDF'] and 'fixture: invalid refreshed PDF' in errs, (seen, errs)


if __name__ == '__main__':
    for name, func in list(globals().items()):
        if name.startswith('test_') and (len(sys.argv) == 1 or name in sys.argv[1:]):
            func()
            print('[ok ]', name)
