#!/usr/bin/env python3
"""Regression controls for final verification findings R01–R03."""
import io
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import zipfile

from test_fix_bugs_20261231_verified import p, repair_refresh, spreadsheet_converter, write_workbook


def test_transitive_compile_inputs():
    cases = [
        (r'\usepackage{local}', 'local.sty', r'\RequirePackage{nested}', 'nested.sty'),
        (r'\documentclass{local}', 'local.cls', r'\RequirePackage{nested}', 'nested.sty'),
        (r'\input{part.txt}', 'part.txt', r'\input{nested.tex}', 'nested.tex'),
    ]
    for command, intermediate, reference, leaf in cases:
        main = command if command.startswith(r'\documentclass') else r'\documentclass{article}' + command
        for body, expected in [(reference, True), (r'\iffalse' + reference + r'\fi', False),
                               (r'\verb|' + reference + '|', False), ('unrelated', False)]:
            calls, output, exists = repair_refresh(
                {'main.tex': main, intermediate: body, leaf: 'old'}, edited=leaf)
            assert bool(calls) == expected and not output['errors'] and exists, (
                intermediate, body, calls, output, exists)


def test_root_becomes_fragment():
    for word_sibling in (False, True):
        with TemporaryDirectory() as tmp:
            before, after = Path(tmp)/'before', Path(tmp)/'after'
            for root, source in [(before, r'\documentclass{article}'), (after, 'fragment')]:
                root.mkdir()
                (root/'main.tex').write_text(source)
                (root/'main.pdf').write_bytes(b'old')
                if word_sibling:
                    (root/'main.docx').write_bytes(b'word')
            calls = []
            def refresh(root, src, dst):
                calls.append(src.name)
                return 'not a compile root' if src.suffix == '.tex' else ''
            with patch.object(p, '_refresh_repair_pdf', side_effect=refresh):
                result = p.reconcile_derived_outputs_after_token(after, before, [], rebuild_pdfs=True)
            assert not result['errors'], (word_sibling, calls, result)
            if word_sibling:
                assert calls == ['main.docx'] and result['rebuilt'] == ['main.pdf'], (calls, result)
            else:
                assert not calls and result['removed'] == ['main.pdf'] and not (after/'main.pdf').exists(), (calls, result)


def test_unavailable_workbook_metadata():
    converter = spreadsheet_converter()
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/'book.xlsx'
        write_workbook(path)
        with zipfile.ZipFile(path) as archive:
            parts = {name: archive.read(name) for name in archive.namelist()}
        for part in ('xl/workbook.xml', 'xl/_rels/workbook.xml.rels'):
            raw = parts[part] + b'<!--' + b'x'*4096 + b'-->'
            write_workbook(path, **{part: raw})
            normal = converter.convert_one(str(path), path.name)
            assert normal['status'] == 'converted' and 'sheet: Sheet' in normal['text'], normal
            with patch.object(converter, 'MAX_DOCX_PART_BYTES', 2048):
                result = converter.convert_one(str(path), path.name)
            assert result['status'] == 'converted-partial' and '\n7' in result['text'], (part, result)
            assert any(part in note and note.startswith('xlsx-partial:') for note in result['notes']), result


if __name__ == '__main__':
    for name, func in list(globals().items()):
        if name.startswith('test_') and (len(sys.argv) == 1 or name in sys.argv[1:]):
            func()
            print('[ok ]', name)
