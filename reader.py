#!/bin/env python2.7
# -*- coding: utf-8 -*-

# This file is part of AP - Assistive Prototypes.
#
# AP is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# AP is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with AP. If not, see <http://www.gnu.org/licenses/>.

# Ustawienia: 'parameters' (w gicie, wartosci domyslne) nakladane przez
# 'parameters.local' (poza gitem, zmiany danego komputera). Dzieki temu
# automatyczny 'git merge --ff-only' przy aktualizacji nie wywraca sie na
# lokalnych zmianach uzytkownika, a zapis glosnosci idzie do pliku .local,
# nie do sledzonego 'parameters'.


class reader():
    def __init__(self):
        self.parameters = []
        self.pathToAP = ''

    #-------------------------------------------------------------------------
    def readParameters(self):
        with open( './.pathToAP' ,'r' ) as textFile:
            self.pathToAP = textFile.readline( )

        with open( self.pathToAP + 'parameters', 'r' ) as parametersFile:
            self.parameters = []
            for line in parametersFile:
                self.parameters.append( "".join( line.split() ) )

        local = self._readLocal( self.pathToAP + 'parameters.local' )
        if local:
            self.parameters = self._overlay( self.parameters, local )

    #-------------------------------------------------------------------------
    def getParameters(self):
        return self.parameters

    #-------------------------------------------------------------------------
    def saveVolume(self, value):
        line = "volumeLevel=" + str(value)

        found = False
        for idx, item in enumerate(self.parameters):
            if item.startswith("volumeLevel"):
                self.parameters[idx] = line
                found = True
        if not found:
            self.parameters.append(line)

        # Zapis tylko do parameters.local - sledzony 'parameters' zostaje czysty.
        self._saveLocal( "volumeLevel", line )

    #-------------------------------------------------------------------------
    @staticmethod
    def _paramKey(item):
        return item.split("=", 1)[0]

    #-------------------------------------------------------------------------
    def _readLocal(self, path):
        lines = []
        try:
            localFile = open( path, 'r' )
        except IOError:
            return lines
        try:
            for line in localFile:
                stripped = "".join( line.split() )
                if stripped:
                    lines.append( stripped )
        finally:
            localFile.close()
        return lines

    #-------------------------------------------------------------------------
    def _overlay(self, base, local):
        localKeys = set()
        for item in local:
            localKeys.add( self._paramKey(item) )
        merged = []
        for item in base:
            if item and self._paramKey(item) in localKeys:
                continue
            merged.append( item )
        merged.extend( local )
        return merged

    #-------------------------------------------------------------------------
    def _saveLocal(self, key, newline):
        path = self.pathToAP + 'parameters.local'
        out = []
        for item in self._readLocal( path ):
            if self._paramKey(item) != key:
                out.append( item )
        out.append( newline )
        with open( path, 'w' ) as localFile:
            localFile.write( "\n".join(out) + "\n" )
