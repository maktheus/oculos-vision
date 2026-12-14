// Só no GitHub Pages: roda o mesmo Python do servidor dentro do navegador (Pyodide).
importScripts('https://cdn.jsdelivr.net/pyodide/v0.28.3/full/pyodide.js');

const pronto = (async () => {
  const py = await loadPyodide();
  for (const nome of ['balancear.py', 'dados.py', 'nucleo.py', 'tempos.csv']) {
    const r = await fetch(nome);
    if (!r.ok) throw new Error(`não carregou ${nome}`);
    py.FS.writeFile(nome, await r.text());
  }
  py.runPython(`
import sys, pathlib
sys.path.insert(0, ".")
import nucleo, dados
dados.TEMPOS = pathlib.Path("tempos.csv")
dados.SALBP = pathlib.Path("salbp.zip")`);
  return py;
})();

onmessage = async ({data: {id, url, corpo, zip}}) => {
  try {
    const py = await pronto;
    if (zip) { py.FS.writeFile('salbp.zip', new Uint8Array(zip)); postMessage({id, ok: true, dados: {}}); return; }
    const api = py.pyimport('nucleo').api;
    postMessage({id, ...JSON.parse(api(url, corpo))});
  } catch (e) {
    postMessage({id, ok: false, erro: String(e.message || e)});
  }
};
