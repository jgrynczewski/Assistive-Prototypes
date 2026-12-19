# -*- coding: utf-8 -*-
"""Tests of ap_log.py (no wx): python test_ap_log.py - Python 2.7 and 3."""

from __future__ import print_function

import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest

import ap_log

LINE = re.compile(r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d (DEBUG|INFO|WARNING|ERROR|CRITICAL) ')


class Memory(logging.Handler):
    def __init__(self):
        logging.Handler.__init__(self, logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record)

    def messages(self, level=None):
        return [r.getMessage() for r in self.records if level is None or r.levelno == level]


def memory_logger(name):
    logger = logging.getLogger(name)
    logger.handlers = []
    handler = Memory()
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    return logger, handler


class FileTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def read(self, name):
        with open(os.path.join(self.dir, name)) as f:
            return f.read()

    def test_line_format_and_traceback(self):
        logger = logging.getLogger('test_ap_log.format')
        logger.propagate = False
        handler = ap_log.rotating_handler(os.path.join(self.dir, 'ap.log'))
        logger.addHandler(handler)
        try:
            raise ValueError('x')
        except ValueError:
            ap_log.log_exception(*sys.exc_info(), logger=logger)
        handler.close()
        lines = self.read('ap.log').splitlines()
        self.assertTrue(LINE.match(lines[0]), lines[0])
        self.assertIn('ERROR test_ap_log.format: wyjatek ValueError', lines[0])
        self.assertTrue(any(line.startswith('Traceback') for line in lines[1:]))

    def test_rotation(self):
        logger = logging.getLogger('test_ap_log.rotation')
        logger.propagate = False
        handler = ap_log.rotating_handler(os.path.join(self.dir, 'ap.log'), max_bytes=200, backups=2)
        logger.addHandler(handler)
        for i in range(50):
            logger.warning('wpis numer %d', i)
        handler.close()
        self.assertEqual(sorted(os.listdir(self.dir)), ['ap.log', 'ap.log.1', 'ap.log.2'])
        self.assertTrue(os.path.getsize(os.path.join(self.dir, 'ap.log')) <= 200)

    def test_rotation_moves_stderr_fd(self):
        # a stand-in for descriptor 2: raw writes after a rotation land in the new ap.log
        path = os.path.join(self.dir, 'ap.log')
        handler = ap_log.rotating_handler(path, max_bytes=200, backups=2)
        handler.stream = handler._open()
        fd = os.dup(handler.stream.fileno())
        handler.stderr_fd = fd
        logger = logging.getLogger('test_ap_log.stderr_fd')
        logger.propagate = False
        logger.addHandler(handler)
        try:
            for i in range(50):
                logger.warning('wpis numer %d', i)
                os.write(fd, b'surowy\n')
            os.write(fd, b'po obroceniu\n')
        finally:
            os.close(fd)
            handler.close()
        self.assertIn('po obroceniu', self.read('ap.log'))

    def test_write_error_stops_nothing(self):
        logger = logging.getLogger('test_ap_log.broken')
        logger.propagate = False
        handler = ap_log.rotating_handler(os.path.join(self.dir, 'nie', 'ma', 'ap.log'))
        logger.addHandler(handler)
        logger.error('nic sie nie stanie')  # the directory is missing - no exception

    def test_file_logger_keeps_its_file(self):
        path = os.path.join(self.dir, 'gra.log')
        logger = ap_log.file_logger('test_ap_log.gra', path, '%(asctime)s %(levelname)s %(message)s')
        self.assertIs(ap_log.file_logger('test_ap_log.gra', path, 'inny'), logger)
        self.assertFalse(logger.propagate)
        logger.info('GET /v1/health -> 0.1 s req=ab12')
        logger.handlers[0].close()
        self.assertTrue(re.match(r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d INFO GET', self.read('gra.log')))

    def test_version(self):
        git = os.path.join(self.dir, '.git')
        os.makedirs(os.path.join(git, 'refs', 'heads'))
        with open(os.path.join(git, 'HEAD'), 'w') as f:
            f.write('ref: refs/heads/main\n')
        self.assertEqual(ap_log.version(self.dir), '?')
        with open(os.path.join(git, 'packed-refs'), 'w') as f:
            f.write('# pack-refs\n1234567890abcdef refs/heads/main\n')
        self.assertEqual(ap_log.version(self.dir), '1234567')
        with open(os.path.join(git, 'refs', 'heads', 'main'), 'w') as f:
            f.write('abcdef0123456789\n')
        self.assertEqual(ap_log.version(self.dir), 'abcdef0')


class StderrTest(unittest.TestCase):
    def test_lines_to_log_and_copy(self):
        logger, memory = memory_logger('test_ap_log.stderr')

        class Echo(object):
            text = ''

            def write(self, text):
                self.text += text

        echo = Echo()
        stderr = ap_log.StderrToLog(logger, echo)
        stderr.write('Gtk-WARNING: pierwsza')
        self.assertEqual(memory.messages(), [])  # a whole line only
        stderr.write(' linia\ndruga\n\n')
        self.assertEqual(memory.messages(logging.WARNING), ['Gtk-WARNING: pierwsza linia', 'druga'])
        self.assertEqual(echo.text, 'Gtk-WARNING: pierwsza linia\ndruga\n\n')


class ProgramsTest(unittest.TestCase):
    def test_name_only_and_result_unchanged(self):
        logger, memory = memory_logger('test_ap_log.programs')
        calls = []

        def system(command):
            calls.append(command)
            return {'milena_say Tajny tekst': 0, 'gra --x': 2 << 8, 'milena_say Przerwany': 15}[command]

        programs = ap_log.ExternalPrograms(system, logger)
        self.assertEqual(programs('milena_say Tajny tekst'), 0)
        self.assertEqual(programs('gra --x'), 2 << 8)
        self.assertEqual(programs('milena_say Przerwany'), 15)
        self.assertEqual(memory.messages(logging.WARNING), ['program zakonczony bledem program=gra kod=2'])
        self.assertEqual(memory.messages(logging.DEBUG), ['program przerwany program=milena_say sygnal=15'])
        self.assertNotIn('Tajny', ' '.join(memory.messages()))
        self.assertIsNone(programs.running)

    def test_program_name(self):
        self.assertEqual(ap_log.program_name('bash -c "source x && python main.py"'), 'bash')
        self.assertEqual(ap_log.program_name('/usr/bin/pisak'), 'pisak')
        self.assertEqual(ap_log.program_name('A=1 pisak'), 'pisak')
        self.assertEqual(ap_log.program_name(''), '?')

    def test_running_marked_in_main_thread(self):
        seen = []
        programs = ap_log.ExternalPrograms(lambda command: seen.append(programs.running) or 0)
        programs('pisak')
        self.assertEqual(seen[0][0], 'pisak')
        worker = threading.Thread(target=programs, args=('milena_say a',))
        worker.start()
        worker.join()
        self.assertIsNone(seen[1])  # not the window loop - nothing to mark


class Clock(object):
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class WatchdogTest(unittest.TestCase):
    def make(self, programs=None, on_tick=None):
        self.logger, self.memory = memory_logger('test_ap_log.watchdog')
        self.queued = []
        self.clock = Clock()
        frame = sys._getframe()
        return ap_log.Watchdog(self.queued.append, programs, on_tick, self.logger, hang_after=20,
                               clock=self.clock, frames=lambda: {42: frame}, main_ident=42)

    def test_answering_loop_is_quiet(self):
        ticks = []
        dog = self.make(on_tick=lambda: ticks.append(1))
        for _ in range(60):
            dog.check()
            self.clock.now += 1
            while self.queued:
                self.queued.pop()()
        self.assertEqual(self.memory.records, [])
        self.assertEqual(len(ticks), 60)

    def test_hang_reported_once_then_back(self):
        dog = self.make()
        dog.check()  # ping queued, never run
        for _ in range(40):
            self.clock.now += 1
            dog.check()
        errors = self.memory.messages(logging.ERROR)
        self.assertEqual(len(errors), 1)
        self.assertIn('petla okien nie odpowiada od 20 s', errors[0])
        self.assertIn('test_hang_reported_once_then_back', errors[0])  # the stack of the main thread
        self.queued.pop()()
        self.assertEqual(self.memory.messages(logging.WARNING), ['petla okien znow odpowiada po 40 s'])

    def test_waiting_for_program_is_not_a_hang(self):
        programs = ap_log.ExternalPrograms(lambda command: 0)
        programs.running = ('pisak', 1000.0)
        dog = self.make(programs)
        dog.check()
        for _ in range(100):
            self.clock.now += 1
            dog.check()
        self.assertEqual(self.memory.messages(logging.ERROR), [])
        self.assertEqual(self.memory.messages(logging.INFO), ['AP czeka na program program=pisak'])
        programs.running = None
        self.queued.pop()()
        self.assertIn('program skonczony, AP wraca program=pisak', self.memory.messages(logging.INFO)[1])

    def test_tick_error_stops_nothing(self):
        dog = self.make(on_tick=lambda: 1 / 0)
        dog.check()
        self.queued.pop()()
        self.assertFalse(dog.pending)


class ScreensTest(unittest.TestCase):
    def test_open_and_close(self):
        logger, memory = memory_logger('test_ap_log.screens')
        screens = ap_log.Screens(logger)
        screens.update([(1, 'ap.main_menu')])
        screens.update([(1, 'ap.main_menu'), (2, 'modules.music.music')])
        screens.update([(1, 'ap.main_menu'), (2, 'modules.music.music')])
        screens.update([(1, 'ap.main_menu')])
        self.assertEqual(memory.messages(), ['ekran otwarty modul=ap.main_menu', 'ekran otwarty modul=modules.music.music',
                                             'ekran zamkniety modul=modules.music.music'])


class SetupTest(unittest.TestCase):
    """setup() in a separate process: it changes the whole process."""

    CHILD = """
import logging, os, sys
sys.path.insert(0, sys.argv[2])
import ap_log
ap_log.setup(sys.argv[1])
logging.getLogger('board').info('kafel modul=Board numer=3')
sys.stderr.write('z pythona\\n')
os.system('echo surowy >&2; exit 3')
raise KeyError('k')
"""

    def test_whole_process(self):
        import subprocess
        directory = tempfile.mkdtemp()
        try:
            path = os.path.join(directory, 'ap.log')
            child = subprocess.Popen([sys.executable, '-c', self.CHILD, path, os.path.dirname(os.path.abspath(ap_log.__file__))],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            out, err = child.communicate()
            self.assertEqual(child.returncode, 1)
            with open(path) as f:
                text = f.read()
            lines = text.splitlines()
            self.assertIn('INFO ap: AP start wersja=', lines[0])
            self.assertIn('INFO board: kafel modul=Board numer=3', text)
            self.assertIn('WARNING stderr: z pythona', text)
            self.assertIn('surowy', text)  # descriptor 2: a program started by AP
            self.assertIn('WARNING ap: program zakonczony bledem program=echo kod=3', text)
            self.assertIn('ERROR ap: wyjatek KeyError', text)
            self.assertIn('INFO ap: AP koniec', lines[-1])
            self.assertIn(b'z pythona', err)  # a copy to the terminal
        finally:
            shutil.rmtree(directory)


class RequestTest(unittest.TestCase):
    def test_id_and_level(self):
        a, b = ap_log.request_id(), ap_log.request_id()
        self.assertTrue(re.match(r'^[0-9a-f]{8}$', a))
        self.assertNotEqual(a, b)
        self.assertEqual(ap_log.request_level('GET', 0.2), logging.DEBUG)
        self.assertEqual(ap_log.request_level('POST', 0.2), logging.INFO)
        self.assertEqual(ap_log.request_level('GET', 7), logging.WARNING)

    def test_debug_from_environment(self):
        old = os.environ.get('ABLELAB_LOG')
        try:
            os.environ['ABLELAB_LOG'] = 'debug'
            self.assertEqual(ap_log.level(), logging.DEBUG)
            os.environ['ABLELAB_LOG'] = ''
            self.assertEqual(ap_log.level(), logging.INFO)
        finally:
            if old is None:
                os.environ.pop('ABLELAB_LOG', None)
            else:
                os.environ['ABLELAB_LOG'] = old


if __name__ == '__main__':
    unittest.main()
