import 'dart:async';
import 'dart:convert';
import 'dart:developer' as developer;
import 'dart:js_interop';

import 'package:web/web.dart' as web;

import '/classes/log_levels.dart';
import 'growth_engine.dart';

const _channel = 'rcpchgrowth';

// Long enough for a first visit on a slow connection to download Pyodide
// (~30MB) and start it.
const _startupTimeout = Duration(minutes: 3);

_WebGrowthEngine? _instance;

GrowthEngine? growthEngine() => _instance ??= _WebGrowthEngine();

/// Talks to web/rcpchgrowth/index.html in an invisible iframe with
/// postMessage. See that file for the message protocol.
class _WebGrowthEngine implements GrowthEngine {
  late final web.HTMLIFrameElement _frame;
  final _available = Completer<bool>();
  final _pending = <int, Completer<GrowthEngineResponse>>{};
  int _nextId = 0;

  _WebGrowthEngine() {
    web.window.addEventListener('message', _onMessage.toJS);

    _frame = web.HTMLIFrameElement()
      ..src = 'rcpchgrowth/index.html'
      ..title = 'rcpchgrowth'
      ..ariaHidden = 'true'
      ..tabIndex = -1;
    _frame.style
      ..display = 'none'
      ..position = 'absolute'
      ..width = '0'
      ..height = '0'
      ..border = '0';
    _frame.onerror = ((web.Event _) => _fail('iframe failed to load')).toJS;

    web.document.body!.append(_frame);

    Timer(_startupTimeout, () => _fail('timed out starting'));
  }

  @override
  Future<bool> get available => _available.future;

  void _fail(String reason) {
    if (_available.isCompleted) return;

    developer.log(
      'Local growth engine unavailable: $reason',
      level: LogLevel.warning,
      name: 'GrowthEngine',
    );
    _available.complete(false);

    for (final request in _pending.values) {
      request.completeError(Exception('Local growth engine unavailable'));
    }
    _pending.clear();
  }

  void _onMessage(web.MessageEvent event) {
    if (event.origin != web.window.location.origin) return;
    if (!event.source.strictEquals(_frame.contentWindow).toDart) return;

    final data = event.data.dartify();
    if (data is! Map || data['channel'] != _channel) return;

    switch (data['type']) {
      case 'ready':
        developer.log(
          'Local growth engine ready: ${data['versions']}',
          level: LogLevel.info,
          name: 'GrowthEngine',
        );
        if (!_available.isCompleted) _available.complete(true);
      case 'failed':
        _fail('${data['error']}');
      case 'response':
        final request = _pending.remove((data['id'] as num).toInt());
        if (request == null) return;

        final response =
            jsonDecode(data['response'] as String) as Map<String, dynamic>;
        request.complete((
          statusCode: response['ok'] == true
              ? 200
              : (response['status'] as num).toInt(),
          body: jsonEncode(response['body']),
        ));
    }
  }

  @override
  Future<GrowthEngineResponse> post(
    String endpoint,
    Map<String, dynamic> body,
  ) async {
    if (!await available) {
      throw Exception('Local growth engine unavailable');
    }

    final id = _nextId++;
    final completer = Completer<GrowthEngineResponse>();
    _pending[id] = completer;

    _frame.contentWindow!.postMessage(
      {
        'channel': _channel,
        'id': id,
        'method': endpoint,
        'body': jsonEncode(body),
      }.jsify(),
      web.window.location.origin.toJS,
    );

    return completer.future;
  }
}
