"""Keep argument/domain entrypoint tests separate from real process contracts."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import execution_contract as c
import operation_context
import production_fixtures as fixtures
import read_context
from catalog_retrieval import runtime


class CLIEntrypointTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='cpb-entrypoint-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.script = self.root / 'entry point.py'
        self.environment = {**os.environ, 'CPB_HOME': str(self.root / 'home'),
                            'CPB_ENTRYPOINT_FIXTURE': 'selected'}

    def program(self, source):
        self.script.write_text(source, encoding='utf-8')
        return [sys.executable, str(self.script)]

    def test_entrypoint_matches_real_argument_output_and_exit_semantics(self):
        argv = self.program('''import json, os, sys
from pathlib import Path
print(json.dumps({'argv': sys.argv[2:], 'cwd': str(Path.cwd()),
    'selected': os.environ['CPB_ENTRYPOINT_FIXTURE']}, ensure_ascii=False), flush=True)
sys.stdout.buffer.write('日本語\\r\\n'.encode('utf-8'))
print('diagnostic', file=sys.stderr)
raise SystemExit(json.loads(sys.argv[1]))
''')
        for code in (None, 0, 7, 'synthetic exit text'):
            with self.subTest(code=code):
                selected = [*argv, json.dumps(code), 'two words', 'quote"value', 'tail\\']
                actual = fixtures.run_entrypoint(selected, cwd=self.root, env=self.environment)
                process = subprocess.run(selected, cwd=self.root, env=self.environment,
                    capture_output=True, text=True, encoding='utf-8', timeout=30)
                self.assertEqual(actual.args, process.args)
                self.assertEqual(actual.returncode, process.returncode)
                self.assertEqual(actual.stdout, process.stdout)
                self.assertEqual(actual.stderr, process.stderr)
                report = json.loads(actual.stdout.splitlines()[0])
                self.assertEqual(report, {'argv': selected[3:], 'cwd': str(self.root), 'selected': 'selected'})

    def test_runtime_contexts_and_process_globals_restore_the_callers_exact_objects(self):
        argv = self.program('''import os, sys, tempfile
import execution_contract as c
import operation_context, read_context
from catalog_retrieval import runtime
assert runtime._PACK_SETTINGS is None and runtime._PACK_CATALOG_CACHE is None
assert not runtime._CORPUS_CACHE and not c._ROOTS
assert operation_context.current() is None and read_context.call_scope() is None
runtime._PACK_SETTINGS = 'invocation settings'
runtime._CORPUS_CACHE['invocation'] = 'owned only here'
c._ROOTS['invocation'] = 'owned only here'
operation_context._CURRENT.set('invocation context')
read_context._PUBLIC_CALL.set({'invocation': True})
os.environ['CPB_ENTRYPOINT_FIXTURE'] = 'changed'
sys.argv.append('changed')
sys.path.append('changed')
tempfile.tempdir = 'changed'
os.chdir('..')
print('completed')
''')
        settings, catalog, search = object(), object(), object()
        corpus = {'caller': object()}
        roots = {'caller': object()}
        saved = {name: getattr(sys, name) for name in
                 ('argv', 'path', 'stdin', 'stdout', 'stderr', '__stdin__', '__stdout__', '__stderr__')}
        environment, directory, tempdir = dict(os.environ), Path.cwd(), tempfile.tempdir
        main = sys.modules['__main__']
        with contextlib.ExitStack() as scope:
            for name, value in (('_PACK_SETTINGS', settings), ('_PACK_CATALOG_CACHE', catalog),
                                ('_SEARCH_INDEX_CACHE', search), ('_CORPUS_CACHE', corpus)):
                scope.enter_context(patch.object(runtime, name, value))
            scope.enter_context(patch.object(c, '_ROOTS', roots))
            scope.enter_context(read_context.public_call())
            reads = read_context.call_scope()
            reads['caller'] = object()
            operation = object()
            token = operation_context._CURRENT.set(operation)
            scope.callback(operation_context._CURRENT.reset, token)
            result = fixtures.run_entrypoint(argv, cwd=self.root, env=self.environment)
            self.assertEqual(result.stdout, 'completed\n')
            self.assertIs(runtime._PACK_SETTINGS, settings)
            self.assertIs(runtime._PACK_CATALOG_CACHE, catalog)
            self.assertIs(runtime._SEARCH_INDEX_CACHE, search)
            self.assertIs(runtime._CORPUS_CACHE, corpus)
            self.assertEqual(set(corpus), {'caller'})
            self.assertIs(c._ROOTS, roots)
            self.assertEqual(set(roots), {'caller'})
            self.assertIs(read_context.call_scope(), reads)
            self.assertIs(operation_context.current(), operation)
        for name, value in saved.items():
            self.assertIs(getattr(sys, name), value, name)
        self.assertIs(sys.modules['__main__'], main)
        self.assertEqual(dict(os.environ), environment)
        self.assertEqual(Path.cwd(), directory)
        self.assertEqual(tempfile.tempdir, tempdir)

    def test_entrypoint_does_not_reconfigure_read_or_close_the_callers_input(self):
        argv = self.program('''import stdio_utf8, sys
stdio_utf8.configure()
assert sys.stdin.encoding == 'utf-8'
assert sys.stdin.read() == ''
sys.stdin.close()
print('completed')
''')
        with io.TextIOWrapper(io.BytesIO(b'caller input'), encoding='ascii', errors='ignore') as caller:
            with patch.object(sys, 'stdin', caller), patch.object(sys, '__stdin__', caller):
                result = fixtures.run_entrypoint(argv, cwd=self.root, env=self.environment)
                self.assertEqual(result.stdout, 'completed\n')
                self.assertIs(sys.stdin, caller)
                self.assertIs(sys.__stdin__, caller)
                self.assertEqual((caller.encoding, caller.errors), ('ascii', 'ignore'))
                self.assertFalse(caller.closed)
                self.assertEqual(caller.read(), 'caller input')

    def test_unhandled_exceptions_are_not_completed_process_results(self):
        argv = self.program('''import os, sys
from cli_entrypoint_exception_probe import failure
os.environ['CPB_ENTRYPOINT_FIXTURE'] = 'changed'
sys.argv.append('changed')
os.chdir('..')
raise failure
''')
        probe = types.ModuleType('cli_entrypoint_exception_probe')
        before = (sys.argv, sys.stdout, sys.stderr, Path.cwd(), dict(os.environ))
        with patch.dict(sys.modules, {probe.__name__: probe}):
            for failure in (RuntimeError('unhandled fixture'), KeyboardInterrupt('unhandled interrupt')):
                with self.subTest(failure=type(failure).__name__):
                    probe.failure = failure
                    with self.assertRaises(type(failure)) as caught:
                        fixtures.run_entrypoint(argv, cwd=self.root, env=self.environment)
                    self.assertIs(caught.exception, failure)
                    self.assertIs(sys.argv, before[0])
                    self.assertIs(sys.stdout, before[1])
                    self.assertIs(sys.stderr, before[2])
                    self.assertEqual(Path.cwd(), before[3])
                    self.assertEqual(dict(os.environ), before[4])

    def test_each_call_selects_its_current_environment_and_file_bytes(self):
        argv = self.program('''import json, os
from pathlib import Path
from catalog_retrieval import runtime
assert runtime._PACK_SETTINGS is None and runtime._PACK_CATALOG_CACHE is None
runtime._PACK_SETTINGS = 'previous invocation must not retain this'
print(json.dumps({'source': Path('input.txt').read_text(), 'home': os.environ['CPB_HOME']}))
''')
        source = self.root / 'input.txt'
        source.write_text('first', encoding='utf-8')
        metadata = source.stat()
        first = fixtures.run_entrypoint(argv, cwd=self.root, env=self.environment)
        source.write_text('other', encoding='utf-8')
        os.utime(source, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
        selected = {**self.environment, 'CPB_HOME': str(self.root / 'other home')}
        second = fixtures.run_entrypoint(argv, cwd=self.root, env=selected)
        self.assertEqual(json.loads(first.stdout), {'source': 'first', 'home': self.environment['CPB_HOME']})
        self.assertEqual(json.loads(second.stdout), {'source': 'other', 'home': selected['CPB_HOME']})

    def test_thread_calls_are_rejected_before_changing_global_state(self):
        argv = self.program("from pathlib import Path\nPath('called').touch()\n")
        before = (sys.argv, Path.cwd(), dict(os.environ))
        with ThreadPoolExecutor(1) as threads:
            result = threads.submit(fixtures.run_entrypoint, argv, cwd=self.root, env=self.environment)
            with self.assertRaisesRegex(RuntimeError, 'main thread'):
                result.result(timeout=30)
        self.assertIs(sys.argv, before[0])
        self.assertEqual(Path.cwd(), before[1])
        self.assertEqual(dict(os.environ), before[2])
        self.assertFalse((self.root / 'called').exists())

    def test_fresh_module_state_is_a_real_process_contract(self):
        (self.root / 'cli_entrypoint_module_probe.py').write_text('count = 0\n', encoding='utf-8')
        argv = self.program('''import cli_entrypoint_module_probe as state
state.count += 1
print(state.count)
''')
        self.addCleanup(sys.modules.pop, 'cli_entrypoint_module_probe', None)
        local = [fixtures.run_entrypoint(argv, cwd=self.root, env=self.environment).stdout for _ in range(2)]
        self.assertEqual(local, ['1\n', '2\n'])
        processes = [subprocess.run(argv, cwd=self.root, env=self.environment,
            capture_output=True, text=True, encoding='utf-8', timeout=30) for _ in range(2)]
        self.assertEqual([result.returncode for result in processes], [0, 0])
        self.assertEqual([result.stdout for result in processes], ['1\n', '1\n'])


class FixtureBytecodeTests(unittest.TestCase):
    def setUp(self):
        import importlib.util
        import py_compile
        temporary = tempfile.TemporaryDirectory(prefix='cpb-fixture-bytecode-')
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.original = self.work / 'original'
        self.copied = self.work / 'copied'
        for root in (self.original, self.copied):
            root.mkdir()
            (root / 'fixture_module.py').write_text(
                "VALUE = 'first'\ndef location():\n    return __file__\n", encoding='utf-8')
        self.module = self.copied / 'fixture_module.py'
        origin = self.original / self.module.name
        cache = self.original / '__pycache__' / Path(importlib.util.cache_from_source(str(origin))).name
        self.origin_cache = Path(py_compile.compile(str(origin), cfile=str(cache),
            doraise=True, invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH))

    def test_reused_checked_bytecode_is_independent_and_observes_later_source_edits(self):
        outside = self.work / 'outside-cache'
        with patch.object(sys, 'pycache_prefix', str(outside)), \
                patch('py_compile.compile', side_effect=AssertionError('unchanged source was compiled')):
            counts = fixtures.prepare_fixture_bytecode(self.original, self.copied)
        self.assertEqual(counts, {'reused': 1, 'compiled': 0})
        cache, = (self.copied / '__pycache__').glob('*.pyc')
        expected = self.origin_cache.read_bytes()
        self.assertEqual(cache.read_bytes(), expected)
        self.assertFalse(os.path.samefile(cache, self.origin_cache))
        self.assertFalse(outside.exists())
        probe = (
            "import json, sys\n"
            "compiled = []\n"
            "def observe(event, arguments):\n"
            "    if event == 'compile' and str(arguments[1]).endswith('fixture_module.py'):\n"
            "        compiled.append(arguments[1])\n"
            "sys.addaudithook(observe)\n"
            "import fixture_module\n"
            "print(json.dumps({'value': fixture_module.VALUE, 'compiled': compiled,\n"
            "    'file': fixture_module.location(), 'code': fixture_module.location.__code__.co_filename}))\n"
        )
        environment = {key: value for key, value in os.environ.items() if key != 'PYTHONPYCACHEPREFIX'}
        def imported():
            process = subprocess.run([sys.executable, '-B', '-c', probe], cwd=self.copied,
                env=environment, capture_output=True, text=True, encoding='utf-8', timeout=30)
            self.assertEqual(process.returncode, 0, process.stderr)
            return json.loads(process.stdout)
        location = {'file': str(self.module), 'code': str(self.module)}
        self.assertEqual(imported(), {'value': 'first', 'compiled': [], **location})
        before = self.module.stat()
        self.module.write_text(self.module.read_text(encoding='utf-8').replace("'first'", "'later'"),
                               encoding='utf-8')
        os.utime(self.module, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual((self.module.stat().st_size, self.module.stat().st_mtime_ns),
                         (before.st_size, before.st_mtime_ns))
        self.assertEqual(imported(), {'value': 'later', 'compiled': [str(self.module)], **location})
        self.assertEqual(cache.read_bytes(), expected)
        cache.write_bytes(b'changed receiving cache')
        self.assertEqual(self.origin_cache.read_bytes(), expected)

    def test_missing_unchecked_and_stale_caches_compile_the_receiving_source(self):
        import importlib.util
        import marshal
        import py_compile
        expected = self.origin_cache.read_bytes()
        variants = [None, expected[:16], b'bad!' + expected[4:],
                    expected[:4] + b'\x01\x00\x00\x00' + expected[8:],
                    expected[:8] + b'0' * 8 + expected[16:],
                    expected[:16] + b'bad payload', expected[:16] + marshal.dumps(None)]
        for raw in variants:
            with self.subTest(cache=raw[:16] if raw is not None else None):
                if raw is None:
                    self.origin_cache.unlink(missing_ok=True)
                else:
                    self.origin_cache.write_bytes(raw)
                with patch('py_compile.compile', wraps=py_compile.compile) as compile_source:
                    counts = fixtures.prepare_fixture_bytecode(self.original, self.copied)
                self.assertEqual(counts, {'reused': 0, 'compiled': 1})
                self.assertEqual(compile_source.call_count, 1)
                cache, = (self.copied / '__pycache__').glob('*.pyc')
                self.assertEqual(cache.read_bytes()[8:16], importlib.util.source_hash(self.module.read_bytes()))
        self.origin_cache.write_bytes(expected)
        self.module.write_text("VALUE = 'later'\n", encoding='utf-8')
        self.assertEqual(fixtures.prepare_fixture_bytecode(self.original, self.copied),
                         {'reused': 0, 'compiled': 1})


if __name__ == '__main__':
    import stdio_utf8
    stdio_utf8.configure()
    unittest.main()
