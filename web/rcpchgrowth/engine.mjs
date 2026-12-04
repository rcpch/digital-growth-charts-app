// Loads Pyodide, the vendored Python packages and bridge.py from alongside
// this file. Everything is served from the app's own origin, so once the
// files are cached no network access is needed.
//
// The packages are vendored by s/fetch-pyodide.

// `indexURL` overrides where Pyodide loads itself from (Node needs a path).
export async function startEngine(baseUrl = new URL('./', import.meta.url), { indexURL } = {}) {
  const pyodideUrl = new URL('pyodide/', baseUrl);

  const { loadPyodide } = await import(new URL('pyodide.mjs', pyodideUrl).href);

  const [manifest, bridgeSource, pyodide] = await Promise.all([
    fetch(new URL('manifest.json', pyodideUrl)).then(checked).then((r) => r.json()),
    fetch(new URL('bridge.py', baseUrl)).then(checked).then((r) => r.text()),
    loadPyodide({ indexURL: indexURL ?? pyodideUrl.href }),
  ]);

  await pyodide.loadPackage([
    ...manifest.packages,
    ...manifest.wheels.map((wheel) => new URL(wheel, pyodideUrl).href),
  ]);

  const bridge = pyodide.runPython(bridgeSource + '\nhandle');

  return {
    versions: { pyodide: manifest.pyodide, rcpchgrowth: manifest.rcpchgrowth },
    // Takes and returns JSON strings, see handle() in bridge.py
    handle: (method, body) => bridge(method, body),
  };
}

function checked(response) {
  if (!response.ok) {
    throw new Error(`${response.url}: ${response.status} ${response.statusText}`);
  }
  return response;
}
