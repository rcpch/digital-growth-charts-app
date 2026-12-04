import 'growth_engine_stub.dart'
    if (dart.library.js_interop) 'growth_engine_web.dart'
    as platform;

/// A response from the growth engine, shaped like an HTTP response from the
/// RCPCH Digital Growth Charts API so that it can be handled the same way.
typedef GrowthEngineResponse = ({int statusCode, String body});

/// Runs the rcpchgrowth Python library locally, so that calculations work
/// without network access.
///
/// On the web this is Pyodide running in a hidden iframe (see
/// web/rcpchgrowth/index.html), which is vendored into the build by
/// s/fetch-pyodide. Other platforms have no local engine yet and use the API.
abstract class GrowthEngine {
  /// The engine for this platform, or null if there isn't one. The first
  /// access starts the engine loading, which takes a few seconds, so this is
  /// touched early in main().
  static GrowthEngine? get instance => platform.growthEngine();

  /// Completes with true once the engine is ready to take requests, or false
  /// if it failed to start.
  Future<bool> get available;

  /// Sends a request for one of the UK-WHO endpoints of the API:
  /// 'calculation', 'chart-coordinates' or 'fictional-child-data'. `body` is
  /// the API request body.
  Future<GrowthEngineResponse> post(String endpoint, Map<String, dynamic> body);
}
