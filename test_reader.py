# -*- coding: utf-8 -*-
# Test nakladki parameters.local (P3.0). Dziala pod Python 2.7 i 3.
# Uruchomienie: python test_reader.py  (z katalogu repo)

import os
import shutil
import tempfile
import unittest

from reader import reader


def paramsDict(items):
    out = {}
    for item in items:
        if "=" in item:
            key, value = item.split("=", 1)
            out[key] = value
    return out


class ParametersLocalTest(unittest.TestCase):
    def setUp(self):
        self.oldCwd = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        os.chdir(self.tmp)
        # reader czyta ./.pathToAP, a w nim sciezke zakonczona separatorem
        with open(os.path.join(self.tmp, ".pathToAP"), "w") as f:
            f.write(self.tmp + os.sep)
        self._writeParams("parameters",
                          ["timeGap=2500", "volumeLevel = 40", "control=switch"])

    def tearDown(self):
        os.chdir(self.oldCwd)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _writeParams(self, name, lines):
        with open(os.path.join(self.tmp, name), "w") as f:
            f.write("\n".join(lines) + "\n")

    def _readRaw(self, name):
        with open(os.path.join(self.tmp, name), "r") as f:
            return f.read()

    def test_bez_local_dziala_jak_dotad(self):
        r = reader()
        r.readParameters()
        p = paramsDict(r.getParameters())
        self.assertEqual(p["timeGap"], "2500")
        self.assertEqual(p["volumeLevel"], "40")
        self.assertEqual(p["control"], "switch")

    def test_local_nadpisuje_tylko_swoje_klucze(self):
        self._writeParams("parameters.local", ["volumeLevel=10", "timeGap=4000"])
        r = reader()
        r.readParameters()
        p = paramsDict(r.getParameters())
        self.assertEqual(p["volumeLevel"], "10")   # z local
        self.assertEqual(p["timeGap"], "4000")     # z local
        self.assertEqual(p["control"], "switch")   # z domyslnych
        # kazdy klucz wystepuje raz
        keys = [i.split("=", 1)[0] for i in r.getParameters() if "=" in i]
        self.assertEqual(len(keys), len(set(keys)))

    def test_local_moze_dodac_nowy_klucz(self):
        self._writeParams("parameters.local", ["nowyKlucz=xyz"])
        r = reader()
        r.readParameters()
        p = paramsDict(r.getParameters())
        self.assertEqual(p["nowyKlucz"], "xyz")
        self.assertEqual(p["timeGap"], "2500")

    def test_saveVolume_pisze_do_local_nie_do_parameters(self):
        before = self._readRaw("parameters")
        r = reader()
        r.readParameters()
        r.saveVolume(55)
        # sledzony 'parameters' nietkniety -> git merge --ff-only sie nie wywroci
        self.assertEqual(self._readRaw("parameters"), before)
        # nowa glosnosc w parameters.local
        localVals = paramsDict([i for i in self._readRaw("parameters.local").split("\n") if i])
        self.assertEqual(localVals["volumeLevel"], "55")
        # sesja w pamieci widzi nowa wartosc
        self.assertEqual(paramsDict(r.getParameters())["volumeLevel"], "55")

    def test_saveVolume_aktualizuje_istniejacy_local(self):
        self._writeParams("parameters.local", ["volumeLevel=10"])
        r = reader()
        r.readParameters()
        r.saveVolume(70)
        localVals = paramsDict([i for i in self._readRaw("parameters.local").split("\n") if i])
        self.assertEqual(localVals["volumeLevel"], "70")
        # bez duplikatu volumeLevel w pliku
        count = sum(1 for i in self._readRaw("parameters.local").split("\n")
                    if i.startswith("volumeLevel"))
        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
