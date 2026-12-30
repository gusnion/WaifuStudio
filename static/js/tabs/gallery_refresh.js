// Los trabajos también pueden terminar en otra ventana, sin eventos de la cola local.
import { api } from "../api.js";
import { $ } from "../dom.js";

export function isGalleryPending(item) {
  return ["queued", "running", "pausing", "paused"].includes(item.status);
}

export function createGalleryReader(panelId, reload, onUnchanged) {
  let latest = 0;
  let timer;
  let pending = false;
  let lastPage;

  function schedule() {
    if (!pending || !$(panelId)?.classList.contains("active")) return;
    timer = setTimeout(() => {
      if (!$(panelId)?.classList.contains("active")) return;
      if (document.hidden) {
        schedule();
        return;
      }
      reload().catch((error) => console.error("Error al refrescar la galería", error));
    }, 2000);
  }

  return async function readPage(url, background) {
    clearTimeout(timer);
    const request = ++latest;
    try {
      const data = await api(url, { timeoutMs: 15000 });
      if (request !== latest) return null;
      const items = data.items || [];
      pending = items.some(isGalleryPending);
      // No volver a cargar miniaturas ni interrumpir la reproducción si nada cambió.
      const page = JSON.stringify([
        url,
        data.count,
        items.map(({ id, status, urls }) => [id, status, urls]),
      ]);
      if (background && page === lastPage) {
        onUnchanged?.(items);
        return null;
      }
      lastPage = page;
      return data;
    } catch (error) {
      if (request === latest && !background) throw error;
      return null;
    } finally {
      if (request === latest) schedule();
    }
  };
}
