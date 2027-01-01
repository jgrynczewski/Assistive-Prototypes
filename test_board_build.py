# -*- coding: utf-8 -*-
"""Tests of board.build (ablelab-plany#183) with wx, pymouse and pygame faked:
python2.7 -m unittest test_board_build (works in Python 3 too)."""

import logging
import sys
import types
import unittest


class FakeTimer(object):
    def __init__(self, *args):
        self.running = False

    def Start(self, *args):
        self.running = True

    def Stop(self):
        self.running = False


class FakeCallLater(FakeTimer):
    pass


class FakeFrame(object):
    def __init__(self, *args, **kwargs):
        self.modal = False
        self.destroyed = False

    def MakeModal(self, modal=True):
        self.modal = modal

    def Destroy(self):
        self.destroyed = True

    def __bool__(self):
        return not self.destroyed
    __nonzero__ = __bool__


def fake_modules():
    wx = types.ModuleType('wx')
    wx.Timer, wx.CallLater, wx.Frame = FakeTimer, FakeCallLater, FakeFrame
    wx.lib = types.ModuleType('wx.lib')
    wx.lib.buttons = types.ModuleType('wx.lib.buttons')
    pymouse = types.ModuleType('pymouse')
    pymouse.PyMouse = object
    pygame = types.ModuleType('pygame')
    pygame.mixer = None
    return {'wx': wx, 'wx.lib': wx.lib, 'wx.lib.buttons': wx.lib.buttons,
            'pymouse': pymouse, 'pygame': pygame}


saved = dict((name, sys.modules.get(name)) for name in fake_modules())
sys.modules.update(fake_modules())
try:
    from modules import board
finally:
    for name, module in saved.items():
        if module is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = module


class HalfBuilt(FakeFrame):
    """Like Board.__init__: registered, modal, scanning - then it fails."""

    def __init__(self, fail=True):
        FakeFrame.__init__(self)
        if board._building is not None:
            board._building.append(self)
        self.MakeModal(True)
        self.stoper = FakeTimer()
        self.stoper.Start(100)
        self.later = FakeCallLater()
        self.later.Start()
        self.voiceStopped = False
        if fail:
            raise ValueError('broken board')

    def _stopVoice(self):
        self.voiceStopped = True


class BuildTest(unittest.TestCase):

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.made = []

    def tearDown(self):
        logging.disable(logging.NOTSET)

    def make(self, fail):
        original = HalfBuilt.__init__

        def init(frame, fail=fail):
            self.made.append(frame)
            original(frame, fail)
        HalfBuilt.__init__ = init
        try:
            return board.build(lambda: HalfBuilt())
        finally:
            HalfBuilt.__init__ = original

    def test_a_board_failing_while_built_is_taken_down(self):
        self.assertIsNone(self.make(fail=True))
        frame = self.made[0]
        self.assertFalse(frame.modal)
        self.assertFalse(frame.stoper.running)
        self.assertFalse(frame.later.running)
        self.assertTrue(frame.voiceStopped)
        self.assertTrue(frame.destroyed)
        self.assertIsNone(board._building)

    def test_a_board_built_is_returned_untouched(self):
        frame = self.make(fail=False)
        self.assertIs(frame, self.made[0])
        self.assertTrue(frame.modal)
        self.assertTrue(frame.stoper.running)
        self.assertFalse(frame.destroyed)
        self.assertIsNone(board._building)


if __name__ == '__main__':
    unittest.main()
