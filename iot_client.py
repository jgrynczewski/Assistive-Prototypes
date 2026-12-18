# -*- coding: utf-8 -*-

import urllib2
import json
import time
import logging
import os

import ap_log

BASE_URL = 'http://localhost:8765/api/v1'
TIMEOUT = 10

LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'iot.log')

# Its own file (rotated) - no logging.basicConfig any more: it took over the
# root logger of the whole AP (ap_log.py, ablelab-plany #137)
_log = ap_log.file_logger('iot', LOG_FILE, '%(asctime)s %(levelname)s %(message)s', logging.DEBUG)


def _request(method, url, body=None):
    """urllib2.Request with X-Request-ID (req= in the log); body - JSON text or None."""
    req_id = ap_log.request_id()
    headers = {'X-Request-ID': req_id}
    if body is not None:
        headers['Content-Type'] = 'application/json'
    req = urllib2.Request(url, body, headers)
    req.get_method = lambda: method
    return req, req_id


def _get(path):
    url = BASE_URL + path
    req, req_id = _request('GET', url)
    _log.info('REQUEST GET %s req=%s', url, req_id)
    start = time.time()
    try:
        response = urllib2.urlopen(req, timeout=TIMEOUT)
        data = json.loads(response.read())
        _log.info('RESPONSE GET %s -> %s req=%s s=%s', url, json.dumps(data), req_id, ap_log.took(start))
        return data
    except Exception as e:
        _log.error('ERROR GET %s -> %s req=%s s=%s', url, e, req_id, ap_log.took(start))
        return None


def _post(path, data=None, timeout=TIMEOUT):
    url = BASE_URL + path
    body = json.dumps(data) if data is not None else '{}'
    req, req_id = _request('POST', url, body)
    _log.info('REQUEST POST %s body=%s req=%s', url, body, req_id)
    start = time.time()
    try:
        response = urllib2.urlopen(req, timeout=timeout)
        result = json.loads(response.read())
        _log.info('RESPONSE POST %s -> %s req=%s s=%s', url, json.dumps(result), req_id, ap_log.took(start))
        return result
    except Exception as e:
        _log.error('ERROR POST %s -> %s req=%s s=%s', url, e, req_id, ap_log.took(start))
        return None


def _put(path, data):
    url = BASE_URL + path
    body = json.dumps(data)
    for attempt in range(1, 4):
        req, req_id = _request('PUT', url, body)
        _log.info('REQUEST PUT %s body=%s attempt=%d req=%s', url, body, attempt, req_id)
        start = time.time()
        try:
            response = urllib2.urlopen(req, timeout=TIMEOUT)
            result = json.loads(response.read())
            _log.info('RESPONSE PUT %s -> %s req=%s s=%s', url, json.dumps(result), req_id, ap_log.took(start))
            return result
        except urllib2.HTTPError as e:
            _log.error('ERROR PUT %s attempt=%d -> %s req=%s s=%s', url, attempt, e, req_id, ap_log.took(start))
            if e.code != 500:
                return None
            if attempt < 3:
                _log.info('RETRY PUT %s in 1s (attempt %d/3)', url, attempt)
                time.sleep(1)
        except Exception as e:
            _log.error('ERROR PUT %s attempt=%d -> %s req=%s s=%s', url, attempt, e, req_id, ap_log.took(start))
            return None
    return None


def discover_devices():
    _log.info('discovery, timeout=30s')
    return _post('/devices/discover', timeout=30)


def get_devices():
    return _get('/devices')


def get_capabilities(device_id):
    return _get('/devices/' + str(device_id) + '/capabilities')


def control_device(device_id, prop, value):
    return _put('/devices/' + str(device_id) + '/control', {'properties': {prop: value}})


def device_effect(device_id, effect):
    return _post('/devices/' + str(device_id) + '/effect', {'effect_name': effect})


def stop_effect(device_id):
    return _post('/devices/' + str(device_id) + '/effect/stop')


def reset_device(device_id):
    _post('/devices/' + str(device_id) + '/effect/stop')
    return _put('/devices/' + str(device_id) + '/control', {'properties': {'power': 'on', 'brightness': 100, 'temperature': 'warm'}})
