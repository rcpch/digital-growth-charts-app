// Runs the engine off the main thread: a same-origin iframe shares the app's
// main thread, so running Pyodide in the frame itself would freeze the UI
// while charts are generated.
import { startEngine } from './engine.mjs';

const engine = startEngine(new URL('./', import.meta.url));

engine.then(
  (e) => postMessage({ type: 'ready', versions: e.versions }),
  (error) => {
    console.error('rcpchgrowth: failed to start', error);
    postMessage({ type: 'failed', error: String(error) });
  },
);

onmessage = async (event) => {
  const { id, method, body } = event.data;

  let response;
  try {
    response = (await engine).handle(method, body);
  } catch (error) {
    response = JSON.stringify({ ok: false, status: 500, body: { detail: String(error) } });
  }

  postMessage({ type: 'response', id, response });
};
