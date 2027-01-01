// The call page of AP (ablelab-plany #80, stage 3), served by wicero_calls.py.
// Ringing: "Dzwoni X. Odebrać?" with TAK / NIE scanned from TAK (each word said
// aloud by the service, as AP's scanning does), a press
// anywhere (the switch is a mouse click or a key) chooses - only after the
// service said the question. Answered: the video of the LiveKit room; the
// button does nothing during the call, only the other person ends it.
// Calling out (stage 4): "Dzwonię: X…" without choices until the other person answers.
// Plain JavaScript without newer syntax - older browsers on Ubuntu 20.04.
(function () {
  'use strict';

  var GONE_MS = 30000;   // the other person's connection gone this long: the end (as in the app)
  var POLL_MS = 300;

  var el = function (id) { return document.getElementById(id); };
  var state = { phase: 'ringing' };
  var scanned = 'yes';         // highlighted choice
  var scanTimer = null;
  var round = 0;               // the service's questions said: after each, our word again
  var chosen = false;
  var room = null;
  var goneTimer = null;
  var reported = false;
  // The service's key of this call (in the address after #): without it the
  // service answers nobody - no other page may answer for the user
  var KEY = location.hash.slice(1);

  function post(path, body) {
    return fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Call-Key': KEY },
                         body: JSON.stringify(body || {}) }).catch(function () {});
  }

  function status(text) { el('status').textContent = text || ''; }

  // --- ringing ---------------------------------------------------------------

  function showRing() {
    var s = state.settings || {};
    document.body.style.background = s.backgroundColour || 'white';
    el('ring').style.color = s.textColour || 'black';
    el('question').textContent = 'Dzwoni ' + (state.name || '') + '. Odebrać?';
    highlight();
  }

  function highlight() {
    var s = state.settings || {};
    ['no', 'yes'].forEach(function (id) {
      var on = id === scanned && state.asked && !chosen;
      el(id).style.borderColor = on ? (s.scanningColour || '#0033FF') : 'transparent';
      el(id).style.background = on ? (s.scanningColour || '#0033FF') : 'transparent';
      el(id).style.color = on ? '#fff' : (s.textColour || 'black');
    });
  }

  function startScanning() {
    if (scanTimer) return;
    scanned = 'yes';  // from TAK (owner 2027-01-01, #229; was NIE)
    highlight();
    post('/scanned', { choice: scanned });
    scanTimer = setInterval(function () {
      scanned = scanned === 'no' ? 'yes' : 'no';
      highlight();
      post('/scanned', { choice: scanned });
    }, (state.settings && state.settings.timeGap) || 2500);
  }

  function press(event) {
    if (event) event.preventDefault();
    if (state.phase !== 'ringing' || !state.asked || chosen) return;  // nothing during the call
    chosen = true;
    clearInterval(scanTimer);
    var yes = scanned === 'yes';
    el('question').textContent = yes ? 'Łączę…' : 'Nie odbierasz.';
    highlight();
    post('/answer', { yes: yes });
  }

  document.addEventListener('mousedown', press, true);
  document.addEventListener('keydown', press, true);
  document.addEventListener('touchstart', press, true);
  document.addEventListener('contextmenu', function (e) { e.preventDefault(); }, true);

  function showDialing() {
    var s = state.settings || {};
    document.body.style.background = s.backgroundColour || 'white';
    el('ring').style.color = s.textColour || 'black';
    el('choices').style.display = 'none';
    el('question').style.flex = '1';
    el('question').textContent = 'Dzwonię: ' + (state.name || '') + '…';
  }

  // --- the call --------------------------------------------------------------

  function showCall() {
    el('ring').style.display = 'none';
    el('call').style.display = 'block';
    document.body.style.background = '#000';
  }

  function ended(text) {
    status(text);
    if (!reported) {
      reported = true;
      post('/ended');
    }
  }

  function otherGone() {
    if (goneTimer || reported) return;
    status('Czekam na połączenie…');
    goneTimer = setTimeout(function () { ended('Połączenie zostało przerwane.'); }, GONE_MS);
  }

  function otherHere() {
    clearTimeout(goneTimer);
    goneTimer = null;
    if (!reported) status('');
  }

  function connect() {
    var LK = window.LivekitClient;
    showCall();
    status('Łączę…');
    room = new LK.Room({ adaptiveStream: true, dynacast: true });
    room
      .on(LK.RoomEvent.TrackSubscribed, function (track) {
        if (track.kind === 'video') {
          track.attach(el('remote'));
        } else {
          var audio = track.attach();
          audio.style.display = 'none';
          document.body.appendChild(audio);
        }
      })
      .on(LK.RoomEvent.TrackUnsubscribed, function (track) { track.detach(); })
      .on(LK.RoomEvent.ParticipantConnected, otherHere)
      .on(LK.RoomEvent.ParticipantDisconnected, otherGone)
      .on(LK.RoomEvent.Disconnected, function () { ended('Połączenie zostało przerwane.'); });
    var camera = !state.settings || state.settings.camera !== false;
    // Only a failed connection ends the call; a missing or busy camera or
    // microphone does not - the call goes on without it
    var device = function (what) {
      return function (error) { console.error(what, error); return null; };
    };
    room.connect(state.url, state.token)
      .then(function () {
        return room.localParticipant.setMicrophoneEnabled(true).catch(device('microphone'))
          .then(function () {
            return camera ? room.localParticipant.setCameraEnabled(true).catch(device('camera')) : null;
          })
          .then(function () { afterJoin(LK, camera); })
          .catch(function (error) {  // the call goes on; the 30 s rule must still watch it
            console.error(error);
            if (room.remoteParticipants.size === 0) otherGone(); else otherHere();
          });
      }, function (error) {
        console.error(error);
        ended('Nie udało się połączyć.');
      });
  }

  function afterJoin(LK, camera) {
    if (camera) {
      var pub = room.localParticipant.getTrackPublication(LK.Track.Source.Camera);
      if (pub && pub.track) {
        pub.track.attach(el('local'));
        el('local').style.display = 'block';
      }
    }
    // The other person joins when both are in; nobody in 30 s - the end
    if (room.remoteParticipants.size === 0) otherGone(); else otherHere();
  }

  // --- the service's state ---------------------------------------------------

  function tick() {
    fetch('/state', { cache: 'no-store', headers: { 'X-Call-Key': KEY } })
      .then(function (r) { return r.json(); })
      .then(function (next) {
        var was = state.phase;
        state = next;
        if (next.phase === 'ringing') {
          if (was !== 'ringing' || !el('question').textContent) showRing();
          if (next.asked && !chosen) {
            if (!scanTimer) startScanning();                 // says its first word itself
            else if (next.round !== round) post('/scanned', { choice: scanned });
            round = next.round;
          }
          if (next.message) el('question').textContent = next.message;
        } else if (next.phase === 'dialing') {
          if (was !== 'dialing' || !el('question').textContent) showDialing();
        } else if (next.phase === 'call') {
          if (!room && next.url && next.token) connect();
          else if (!room) { showCall(); status('Łączę…'); }
        } else if (next.phase === 'over') {
          clearInterval(scanTimer);
          if (room) room.disconnect();
          showCall();
          if (next.message) status(next.message);  // never connected: why
          else if (!reported) status('Rozmowa zakończona.');
        }
      })
      .catch(function () {})
      .then(function () { setTimeout(tick, POLL_MS); });
  }

  tick();
})();
