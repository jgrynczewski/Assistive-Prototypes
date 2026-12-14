#!/usr/bin/env python2.7
# -*- coding: utf-8 -*-

# AP - Assistive Prototypes is a set of interactive prototypes for people with severe expressive, communication disorders.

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

import wxversion
# wxversion.select( '2.8' )

import wx, glob, os, sys, time, psutil, urllib2, zmq
import wx.lib.buttons as bt
import subprocess as sp
from subprocess import Popen, PIPE, STDOUT

from pymouse import PyMouse
from pygame import mixer

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import iot_client
from modules import iot, at_youtube, youtube_menu, wicero, background, kompan, wiersze
import poems

#=============================================================================
class nowe( wx.Frame ):
        def __init__(self, parent, id):

                # context = zmq.Context()
                # self.socket = context.socket(zmq.REQ)
                # self.socket.connect("tcp://localhost:5556")
                
                self.winWidth, self.winHeight = wx.DisplaySize( )

                wx.Frame.__init__( self , parent , id, 'AP News' )
                style = self.GetWindowStyle( )
                self.SetWindowStyle( style | wx.STAY_ON_TOP )
                
                self.parent = parent

                self.Maximize( True )
                self.Centre( True )
                self.MakeModal( True )                

                self.initializeParameters( )
                self.initializeBitmaps( )
                self.createGui( )
                self.createBindings( )

                self.initializeTimer( )

        #-------------------------------------------------------------------------        
        def initializeParameters(self):

		with open( './.pathToAP' ,'r' ) as textFile:
			self.pathToAP = textFile.readline( )

		sys.path.append( self.pathToAP )
		from reader import reader

		reader = reader()
		reader.readParameters()
		parameters = reader.getParameters()

		for item in parameters:
			try:
				setattr(self, item[:item.find('=')], int(item[item.find('=')+1:]))
			except ValueError:
				setattr(self, item[:item.find('=')], item[item.find('=')+1:])			

                # WIERSZE - poems written with Kompan (modules/wiersze.py); the name from a local setting
                self.labels = 'IOT YOUTUBE WICERO ODTWARZACZ KOMPAN WIERSZE PUSTE EXIT'.split( )
                self.poemsLabel = poems.tile_label( )

                self.flag = 'row'
                self.pressFlag = False

                self.numberOfRows = [ 2 ]
                self.numberOfColumns = [ 4 ]
                self.maxRows = [ 3 * item for item in self.numberOfRows ]
                self.maxColumns = [ 2 * item for item in self.numberOfColumns ]

                self.rowIteration = 0
                self.colIteration = 0
                self.countRows = 0
                self.countColumns = 0

                self.numberOfPresses = 1
                self.mouseCursor = PyMouse( )
                
                if self.control != 'tracker':
                        self.mouseCursor = PyMouse( )
                        self.mousePosition = self.winWidth - 4 - self.xBorder, self.winHeight - 4 - self.yBorder
                        self.mouseCursor.move( *self.mousePosition )

                mixer.init( )
                self.switchingSound = mixer.Sound( self.pathToAP + '/sounds/switchSound.ogg' )
                self.pressingSound = mixer.Sound( self.pathToAP + '/sounds/pressSound.ogg' )
                                                        
                if self.switchSound.lower( ) == 'voice' or self.pressSound.lower( ) == 'voice':
                        self.iotSound = mixer.Sound( self.pathToAP + '/sounds/internet_rzeczy.ogg' )
                        self.youtubeSound = mixer.Sound( self.pathToAP + '/sounds/youtube/youtube.ogg' )
                        # Nagranie nazwy kafelka; dopoki go nie ma - glos AP
                        kompanFile = self.pathToAP + '/sounds/kompan.ogg'
                        self.kompanSound = mixer.Sound( kompanFile ) if os.path.exists( kompanFile ) else None
                        self.powrotSound = mixer.Sound( self.pathToAP + '/sounds/powrot.ogg' )
                        self.pusteSound = mixer.Sound( self.pathToAP + '/sounds/puste.ogg' )
                        self.usypiamSound = mixer.Sound( self.pathToAP + '/sounds/usypiam.ogg' )
                        self.oneSound = mixer.Sound( self.pathToAP + '/sounds/rows/1.ogg' )
                        self.twoSound = mixer.Sound( self.pathToAP + '/sounds/rows/2.ogg' )
                        self.threeSound = mixer.Sound( self.pathToAP + '/sounds/rows/3.ogg' )

                self.SetBackgroundColour( 'black' )

        #-------------------------------------------------------------------------        
        def initializeBitmaps(self):
            
            labelFiles = [ item and self.pathToAP + item for item in [ 'icons/modules/iot.png', 'icons/modules/youtube1.png', 'icons/modules/wicero.png', 'icons/modules/odtwarzacz.png', 'icons/modules/kompan.png', None, 'icons/modules/puste.png', 'icons/back.png'] ]

            self.labelbitmaps = { }
            for index in xrange( len(self.labels) ):
                    if self.labels[index] == 'WIERSZE':
                            continue
                    self.labelbitmaps[ self.labels[index] ] = wx.BitmapFromImage( wx.ImageFromStream( open(labelFiles[index], "rb") ) )
            # WIERSZE: no icon - the name as text, the size of the KOMPAN tile
            self.labelbitmaps[ 'WIERSZE' ] = self.textBitmap( self.poemsLabel, ( self.labelbitmaps[ 'KOMPAN' ].GetWidth( ), self.labelbitmaps[ 'KOMPAN' ].GetHeight( ) ) )

        def textBitmap(self, text, size):
            width, height = size
            bitmap = wx.EmptyBitmap( width, height )
            dc = wx.MemoryDC( )
            dc.SelectObject( bitmap )
            dc.SetBackground( wx.Brush( self.backgroundColour ) )
            dc.Clear( )
            fontSize = self.tableFontSize
            while True:
                    dc.SetFont( wx.Font( fontSize, wx.SWISS, wx.NORMAL, wx.BOLD ) )
                    textWidth, textHeight = dc.GetTextExtent( text )
                    if textWidth <= width * 0.9 or fontSize <= 8:
                            break
                    fontSize -= 2
            dc.SetTextForeground( self.textColour )
            dc.DrawText( text, int( ( width - textWidth ) / 2 ), int( ( height - textHeight ) / 2 ) )
            dc.SelectObject( wx.NullBitmap )
            # Transparent background, like the icons: the whole tile shows the scanning colour
            bitmap.SetMask( wx.Mask( bitmap, self.backgroundColour ) )
            return bitmap

        #-------------------------------------------------------------------------
        def createGui(self):
                        
                self.vbox = wx.BoxSizer( wx.VERTICAL )
                self.sizer = wx.GridSizer( self.numberOfRows[ 0 ], self.numberOfColumns[ 0 ], self.xBorder, self.yBorder )

                if self.control != 'tracker':
                        event = eval('wx.EVT_LEFT_DOWN')
                else:
                        event = eval('wx.EVT_BUTTON')
                        
                for i in self.labels:
                        b = bt.GenBitmapButton( self , -1, bitmap = self.labelbitmaps[ i ], name = i )
                        b.Bind( event, self.onPress )
                        b.Bind(wx.EVT_KEY_DOWN, self.onKeyPress)
                        
			self.sizer.Add( b, 0, wx.EXPAND )
		self.vbox.Add( self.sizer, proportion=2, flag=wx.EXPAND | wx.TOP | wx.BOTTOM | wx.LEFT | wx.RIGHT, border=self.xBorder )
		self.SetSizer( self.vbox )
		# ODTWARZACZ - film w tle (YouTube / Wicero, modules/background.py); bez filmu - jak PUSTE
		self.playerTile = [ item.GetWindow( ) for item in self.sizer.GetChildren( ) if item.GetWindow( ).GetName( ) == 'ODTWARZACZ' ][ 0 ]
		self.pusteBitmap = wx.BitmapFromImage( wx.ImageFromStream( open( self.pathToAP + 'icons/modules/puste.png', 'rb' ) ) )
		self.refreshPlayerTile( )

        #-------------------------------------------------------------------------
	def refreshPlayerTile(self):
		bitmap = self.labelbitmaps[ 'ODTWARZACZ' ] if background.has( ) else self.pusteBitmap
		self.playerTile.SetBitmapLabel( bitmap )
		self.playerTile.Refresh( )

	def Show(self, show = True):
		# Powrot z modulu albo z odtwarzacza (EXIT / W TLE z filmu Wicero)
		if show:
			self.refreshPlayerTile( )
		return wx.Frame.Show( self, show )

        #-------------------------------------------------------------------------
	def initializeTimer(self):
		self.stoper = wx.Timer( self )
		self.Bind( wx.EVT_TIMER , self.timerUpdate , self.stoper )

		if self.control != 'tracker':
			self.stoper.Start( self.timeGap )

	#-------------------------------------------------------------------------
	def createBindings(self):
		self.Bind( wx.EVT_CLOSE , self.OnCloseWindow )
		
	#-------------------------------------------------------------------------
	def OnCloseWindow(self , event):
		
		if self.control != 'tracker':
			if True in [ 'debian' in item for item in os.uname( ) ]: #POSITION OF THE DIALOG WINDOW DEPENDS ON WINDOWS MANAGER NOT ON DESKTOP ENVIROMENT. THERE IS NO REASONABLE WAY TO CHECK IN PYTHON WHICH WINDOWS MANAGER IS CURRENTLY RUNNING, BESIDE IT IS POSSIBLE TO FEW WINDOWS MANAGER RUNNING AT THE SAME TIME. I DON'T SEE SOLUTION OF THIS ISSUE, EXCEPT OF CREATING OWN SIGNAL (AVR MICROCONTROLLERS).
				if os.environ.get('KDE_FULL_SESSION'):
					self.mousePosition = self.winWidth/1.7, self.winHeight/1.7
				# elif ___: #for gnome-debian
				# 	self.mousePosition = self.winWidth/6.5, self.winHeight/6.
				else:
					self.mousePosition = self.winWidth/1.8, self.winHeight/1.7
			else:
				self.mousePosition = self.winWidth/1.9, self.winHeight/1.68
			
                        self.mouseCursor.move( *self.mousePosition )

                dial = wx.MessageDialog(self, 'Czy napewno chcesz wyjść z programu?', 'Wyjście',
                                        wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION | wx.STAY_ON_TOP )

                ret = dial.ShowModal( )
                
                if ret == wx.ID_YES:
                        try:
                                if "smplayer" in [psutil.Process( i ).name() for i in psutil.pids( )]:
                                        os.system( 'smplayer -send-action quit' )
                        except TypeError:
                                if "smplayer" in [psutil.Process( i ).name for i in psutil.pids( )]:
                                        os.system( 'smplayer -send-action quit' )
                                        
                        self.Destroy( )
                else:
                        event.Veto( )

                        if self.control != 'tracker':
                                        self.mousePosition = self.winWidth - 4 - self.xBorder, self.winHeight - 4 - self.yBorder
                                        self.mouseCursor.move( *self.mousePosition )        

	#-------------------------------------------------------------------------
	def onExit(self):
		if __name__ == '__main__':
			self.stoper.Stop( )
			self.Destroy( )
		else:
			self.stoper.Stop( )
			self.MakeModal( False )
			self.parent.Show( True )
			if self.control != 'tracker':			
				self.parent.stoper.Start( self.parent.timeGap )

			self.Destroy( )
		
        #-------------------------------------------------------------------------
        def onKeyPress( self, event ):
                keycode = event.GetKeyCode()

                # print keycode

                if keycode == wx.WXK_SPACE:

                        # self.socket.send("Error")
                        os.system("milena_say Zbieranie sygnału")
 
                event.Skip()

        #-------------------------------------------------------------------------
        def onPress( self, event ):
                
                if self.pressSound.lower( ) != 'off':
                        self.pressingSound.play( )
                
                if self.control == 'tracker':
                    if self.pressFlag == False:
                            self.button = event.GetEventObject( )
                            self.button.SetBackgroundColour( self.selectionColour )
                            self.pressFlag = True
                            self.Update()
                            self.label = event.GetEventObject( ).GetName( ).encode( 'utf-8' )
                            self.stoper.Start( 0.15 * self.timeGap )
                            
                    if self.label == 'PISAK':
                            self.stoper.Stop( )
                            time.sleep( 1 )
                            self.Hide( )
                            self.Update( )
                            
                            self.mousePosition = self.winWidth - self.xBorder/2., self.winHeight - self.yBorder/2.
                            self.mouseCursor.move( *self.mousePosition )        
                            
                            os.system("pisak")
                                            
                            self.mousePosition = self.winWidth - 100 - self.xBorder, self.winHeight - 100 - self.yBorder
                            self.mouseCursor.move( *self.mousePosition )        

                            self.Show()
                            self.SetFocus()
                            
                            self.stoper.Start( 0.15 * self.timeGap )
 
                    elif self.label == 'EXERCISES':
                            exercise.exercise( self, id = -1 ).Show( True )
                            self.Hide( )

                    elif self.label == 'AKTUALIZACJE':

                            # cmd = "cd " + self.home + ".pisak && git pull --dry-run | grep -q -v 'Already up-to-date.' && changed=1"
                            # p = Popen( cmd, shell=True, stdin=PIPE, stdout=PIPE, stderr=STDOUT, close_fds=True )
                            # output = p.stdout.read( )
                            
                            # if output[:5] == "fatal":
                            #         os.system("milena_say Brak połączenia z repozytorium zewnętrznym")
                            # elif len(output) == 0:
                            #         os.system("milena_say Brak aktualizacji")
                            # else:
                            #         os.system("cd " + self.home + ".pisak && git pull")
                            #         os.system("milena_say Zaktualizowano pisaka")

                            #         with open( self.home + ".pisak/message", 'r' ) as f:
                            #                 for line in f:
                            #                         if line.strip():
                            #                                 os.system( "milena_say %s " % line )

                               # # blog.blog( parent = self, id = -1 ).Show( True )
                               # # self.Hide( )
                            
                            os.system("milena_say Do poprawienia")
                            pass

                    elif self.label == 'MUSIC':
                            music.music( self, id = -1 ).Show( True )
                            self.Hide( )

                    elif self.label == 'AUDIOBOOK':
                            audiobook.audiobook( self, id = -1 ).Show( True )
                            self.Hide( )

                    elif self.label == 'MOVIES':
                            movie.movie( self, id = -1 ).Show( True )
                            self.Hide( )

                    elif self.label == 'RADIO':
                            if self.internet_on():
                                    radio.radio( parent = self, id = -1 ).Show( True )
                                    self.Hide( )
                            else:
                                    os.system("milena_say Brak połączenia z internetem. Proszę podłączyć komputer do sieci.")
                            

                    elif (self.label == 'NEW'):
                        youtube.youtube( self, id = -1).Show( True )
                        self.Hide( )

                    elif (self.label == 'PUSTE' | self.label == 'PUSTE'):
                        pass
                else:        
                        self.numberOfPresses += 1
                        self.countRows = 0

                        if self.numberOfPresses == 1:

                            if self.flag == 'rest':
                                    self.flag = 'row'
                                    self.rowIteration = 0
                                    self.colIteration = 0 
                                    self.countRows = 0

                            elif self.flag == 'row':
                                    if self.pressSound == "voice":
                                        if (self.rowIteration == 1):
                                                self.oneSound.play()
                                        if (self.rowIteration == 2):
                                                self.twoSound.play()
                                        if (self.rowIteration == 3):
                                                self.threeSound.play()

                                    buttonsToHighlight = range( ( self.rowIteration - 1 ) * self.numberOfColumns[ 0 ], ( self.rowIteration - 1 ) * self.numberOfColumns[ 0 ] + self.numberOfColumns[ 0 ] )
                                    for button in buttonsToHighlight:
                                            item = self.sizer.GetItem( button )
                                            b = item.GetWindow( )
                                            b.SetBackgroundColour( self.selectionColour )
                                            b.SetFocus( )

                                    self.Update()

                                    self.stoper.Stop( )
                                    time.sleep( self.selectionTime/1000. )
                                    self.stoper.Start( self.timeGap )

                                    self.flag = 'columns'
                                    self.colIteration = 0

                            elif self.flag == 'columns':

                                    self.position = ( self.rowIteration - 1 ) * self.numberOfColumns[ 0 ] + self.colIteration - 1

                                    item = self.sizer.GetItem( self.position )
                                    selectedButton = item.GetWindow( )
                                    selectedButton.SetBackgroundColour( self.selectionColour )
                                    selectedButton.SetFocus( )
                                    self.Update( )
                                    
                                    label = self.labels[ self.position ]                            
                                    
                                    if label == 'IOT':
                                        if self.pressSound.lower() == 'voice':
                                            self.iotSound.play()
                                        self.stoper.Stop( )
                                        iot.iot( self, id = -1 ).Show( True )
                                        self.Hide( )

                                    elif label == 'YOUTUBE':
                                        if self.pressSound.lower() == 'voice':
                                            self.youtubeSound.play()
                                        self.stoper.Stop( )
                                        youtube_menu.youtube_menu( self, id = -1 ).Show( True )
                                        self.Hide( )

                                    elif label == 'WICERO':
                                        self.stoper.Stop( )
                                        # Pobiera nadawcow w tle, potem chowa nowe i pokazuje plansze
                                        wicero.open_wicero( self )

                                    elif label == 'ODTWARZACZ':
                                        # Film z tla wraca na ekran; nic w tle - jak PUSTE
                                        if not background.returnTo( self ) and self.pressSound.lower() == 'voice':
                                                self.pusteSound.play()

                                    elif label == 'KOMPAN':
                                        self.stoper.Stop( )
                                        # Sprawdza serwer w tle, potem chowa nowe i pokazuje plansze
                                        kompan.open_kompan( self )

                                    elif label == 'WIERSZE':
                                        self.stoper.Stop( )
                                        # Loads the poems in the background, then hides nowe and shows the board
                                        wiersze.open_wiersze( self )

                                    elif label == 'EXIT':
                                        if self.pressSound.lower() == 'voice':
                                                self.powrotSound.play()
                                        self.onExit()

                                    elif label == 'PUSTE':
                                        if self.pressSound.lower() == 'voice':
                                                self.pusteSound.play()

                                    self.flag = 'row'
                                    self.rowIteration = 0
                                    self.colIteration = 0
                                    self.countColumns = 0
                                    self.countRows = 0

                        else:
                                pass

        #-------------------------------------------------------------------------
        def timerUpdate(self , event):

                if self.control == 'tracker':
                        
                        if self.button.GetBackgroundColour( ) == self.backgroundColour:
                                self.button.SetBackgroundColour( self.selectionColour )
                                
                        else:
                                self.button.SetBackgroundColour( self.backgroundColour )        

                        self.stoper.Stop( )
                        self.pressFlag = False

                else:
                        if self.control != 'tracker':
                                self.mouseCursor.move( *self.mousePosition )        
                                self.numberOfPresses = 0

                        if self.flag == 'rest':
                                pass

                        elif self.countRows < self.maxRows[ 0 ]:

                                if self.flag == 'row':

                                        self.rowIteration = self.rowIteration % self.numberOfRows[ 0 ]

                                        if self.switchSound == "voice":
                                            if (self.rowIteration == 0):
                                                self.oneSound.play()
                                            if (self.rowIteration == 1):
                                                self.twoSound.play()
                                            if (self.rowIteration == 2):
                                                self.threeSound.play()

                                        items = self.sizer.GetChildren( )
                                        for item in items:
                                                b = item.GetWindow( )
                                                if b.Name == "AKTUALIZACJE":
                                                        b.SetBackgroundColour( self.color )
                                                else:
                                                        b.SetBackgroundColour( self.backgroundColour )
                                                b.SetFocus( )

                                        buttonsToHighlight = range( self.rowIteration * self.numberOfColumns[ 0 ], self.rowIteration * self.numberOfColumns[ 0 ] + self.numberOfColumns[ 0 ] )
                                        for button in buttonsToHighlight:
                                                item = self.sizer.GetItem( button )
                                                b = item.GetWindow( )
                                                b.SetBackgroundColour( self.scanningColour )
                                                        
                                                b.SetFocus( )

                                        self.rowIteration += 1
                                        self.countRows += 1

                                elif self.flag == 'columns':
                                        if self.countColumns == self.maxColumns[ 0 ]:
                                                self.flag = 'row'
                                                self.rowIteration = 0
                                                self.colIteration = 0
                                                self.countColumns = 0
                                                self.countRows = 0
                                        else:

                                                self.colIteration = self.colIteration % self.numberOfColumns[ 0 ]

                                                items = self.sizer.GetChildren( )
                                                for item in items:
                                                        b = item.GetWindow( )
                                                        if b.Name == "AKTUALIZACJE":
                                                                b.SetBackgroundColour( self.color )
                                                        else:
                                                                b.SetBackgroundColour( self.backgroundColour )

                                                        b.SetFocus( )

                                                item = self.sizer.GetItem( ( self.rowIteration - 1 ) * self.numberOfColumns[ 0 ] + self.colIteration )
                                                b = item.GetWindow( )
                                                b.SetBackgroundColour( self.scanningColour )
                                                b.SetFocus( )

                                                self.Update( )

                                                if self.switchSound == "voice":
                                                    if (b.Name == "IOT"):
                                                        self.iotSound.play()
                                                    if (b.Name == "YOUTUBE"):
                                                        self.youtubeSound.play()
                                                    if (b.Name == "WICERO"):
                                                        wicero.say( u'Wicero' )
                                                    if (b.Name == "ODTWARZACZ"):
                                                        if background.has( ):
                                                            wicero.say( u'Odtwarzacz' )
                                                        else:
                                                            self.pusteSound.play()
                                                    if (b.Name == "KOMPAN"):
                                                        if self.kompanSound:
                                                            self.kompanSound.play()
                                                        else:
                                                            wicero.say( u'Kompan' )
                                                    if (b.Name == "WIERSZE"):
                                                        wicero.say( self.poemsLabel )
                                                    if (b.Name == "EXIT"):
                                                        self.powrotSound.play()
                                                    if (b.Name == "PUSTE"):
                                                        self.pusteSound.play()

                                                self.colIteration += 1
                                                self.countColumns += 1
                                
                                if self.switchSound.lower( ) == 'on':
                                        self.switchingSound.play( )

                        elif self.countRows == self.maxRows[ 0 ]:
                                if self.switchSound == "voice":
                                        self.usypiamSound.play()
                                self.flag = 'rest'
                                self.countRows += 1

                                items = self.sizer.GetChildren( )

                                for item in items:
                                        b = item.GetWindow( )
                                        if b.Name == "AKTUALIZACJE":
                                                b.SetBackgroundColour( self.color )
                                        else:
                                                b.SetBackgroundColour( self.backgroundColour )
                                        
                                        b.SetFocus( )

                        else:
                                pass

                        # print self.rowIteration, self.colIteration

        #-------------------------------------------------------------------------
        def internet_on( self ):
                try:
                        response = urllib2.urlopen('http://216.58.209.67',timeout=1)
                        return True
                except urllib2.URLError as err:
                        return False

#=============================================================================
if __name__ == '__main__':

        app = wx.App(False)
        frame = nowe( parent = None, id = -1 )
        frame.Show( True )
        app.MainLoop( )
