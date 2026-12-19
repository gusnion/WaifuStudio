const DISMISS_KEY = "waifu.first_run.dismissed";
const RETRY_MS = 5000;
const MAX_ATTEMPTS = 12;
let attempt = 0;
let timer = null;

function humanizeDetail(detail) {
  const text = String(detail || "");
  if (/Errno 111|Connection refused|WinError 10061/i.test(text)) {
    return "Motor ComfyUI desconectado (no responde en el puerto local). Inícialo desde GPU / Nube o revisa la conexión.";
  }
  if (/timed? ?out/i.test(text)) {
    return "El motor ComfyUI tardó demasiado en responder.";
  }
  return text;
}

function renderFirstRun(data) {
  const box = document.getElementById("first-run-banner");
  if (!box) return;
  if (data.ready || sessionStorage.getItem(DISMISS_KEY) === "1") {
    box.classList.add("hidden");
    return;
  }
  box.replaceChildren();
  const title = document.createElement("strong");
  title.textContent = "Comprobación inicial: falta configuración";
  const intro = document.createElement("span");
  intro.textContent = " Resuelve estos elementos antes de generar tu primera imagen:";
  const list = document.createElement("ul");
  for (const item of data.items || []) {
    if (item.ok || !item.required) continue;
    const li = document.createElement("li");
    li.textContent = `${item.label}: ${humanizeDetail(item.detail)}`;
    list.appendChild(li);
  }
  const dismiss = document.createElement("button");
  dismiss.type = "button";
  dismiss.textContent = "Cerrar";
  dismiss.addEventListener("click", () => {
    sessionStorage.setItem(DISMISS_KEY, "1");
    box.classList.add("hidden");
  });
  box.append(title, intro, list, dismiss);
  box.classList.remove("hidden");
}

export async function initFirstRun() {
  if (sessionStorage.getItem(DISMISS_KEY) === "1") return;
  attempt = 0;
  const probe = async () => {
    try {
      const response = await fetch("/api/first-run", { cache: "no-store" });
      if (!response.ok) return;
      const data = await response.json();
      if (data.ready) {
        renderFirstRun(data);
        return;
      }
      if (attempt < MAX_ATTEMPTS) {
        attempt += 1;
        timer = setTimeout(probe, RETRY_MS);
        return;
      }
      renderFirstRun(data);
    } catch {
      if (attempt < MAX_ATTEMPTS) {
        attempt += 1;
        timer = setTimeout(probe, RETRY_MS);
      }
      // El chequeo es informativo; no bloquea el arranque.
    }
  };
  timer = setTimeout(probe, 2000);
}

export function stopFirstRunTimer() {
  if (timer) clearTimeout(timer);
  timer = null;
}
