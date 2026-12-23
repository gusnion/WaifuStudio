let addonsLoaded = false;

function setAddonsStatus(message, error = false) {
  const el = document.getElementById("addons-status");
  if (!el) return;
  el.textContent = message;
  el.classList.toggle("error", Boolean(error));
}

function addonButton(label, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.addEventListener("click", onClick);
  return button;
}

async function loadAddons() {
  const box = document.getElementById("addons-list");
  if (!box) return;
  box.replaceChildren();
  try {
    const [addonsRes, packsRes] = await Promise.all([
      fetch("/api/addons", { cache: "no-store" }),
      fetch("/api/packs", { cache: "no-store" }).catch(() => null),
    ]);
    const data = await addonsRes.json().catch(() => ({}));
    const packsData = packsRes && packsRes.ok ? await packsRes.json().catch(() => ({})) : {};
    const items = data.items || [];
    const packs = packsData.packs || [];

    const total = packs.length + items.length;
    const badge = document.getElementById("packs-total-badge");
    if (badge) {
      badge.textContent = `${total} instalado${total === 1 ? "" : "s"}`;
    }

    if (!total) {
      const empty = document.createElement("div");
      empty.className = "v3-empty-state";
      empty.innerHTML = `
        <svg viewBox="0 0 24 24" width="36" height="36" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
          <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/>
          <polyline points="3.27 6.96 12 12.01 20.73 6.96"/>
          <line x1="12" y1="22.08" x2="12" y2="12"/>
        </svg>
        <h3>Tu biblioteca está vacía</h3>
        <p>Importa un archivo <code>.zip</code> desde el panel izquierdo para añadir Packs Curados (estilos, poses, outfits) o Addons comunitarios.</p>
      `;
      box.appendChild(empty);
      return;
    }

    for (const pack of packs) {
      const card = document.createElement("article");
      card.className = "addon-card v3-pack-card";

      const head = document.createElement("div");
      head.className = "v3-pack-head";
      const title = document.createElement("h3");
      title.textContent = `${pack.name || pack.id} v${pack.version || "1.0"}`;
      const pill = document.createElement("span");
      pill.className = "hub-family-pill";
      pill.textContent = `PACK · ${String(pack.type || "mixed").toUpperCase()}`;
      head.append(title, pill);
      card.appendChild(head);

      if (pack.description) {
        const desc = document.createElement("p");
        desc.className = "v3-pack-desc";
        desc.textContent = pack.description;
        card.appendChild(desc);
      }

      const count = pack.item_count ?? (Array.isArray(pack.items) ? pack.items.length : 0);
      const meta = document.createElement("p");
      meta.className = "field-hint";
      meta.textContent = `${count} ítem${count === 1 ? "" : "s"}${pack.author ? ` · ${pack.author}` : ""}`;
      card.appendChild(meta);

      if (Array.isArray(pack.items) && pack.items.length) {
        const details = document.createElement("details");
        details.className = "v3-pack-items-details";
        const sum = document.createElement("summary");
        sum.textContent = `Ver ítems incluidos (${pack.items.length})`;
        details.appendChild(sum);
        const list = document.createElement("ul");
        list.className = "v3-pack-items-list";
        for (const it of pack.items) {
          const li = document.createElement("li");
          const strong = document.createElement("strong");
          strong.textContent = it.label || it.name || it.id || "Preset";
          const catTag = document.createElement("span");
          catTag.className = "v3-pack-item-cat";
          catTag.textContent = String(it.category || pack.type || "mixed");
          const previewText = it.keywords || it.description || it.prompt || it.preprompt || "";
          const prev = document.createElement("span");
          prev.className = "v3-pack-item-preview";
          prev.textContent = previewText.length > 90 ? `${previewText.slice(0, 90)}…` : previewText;
          li.append(strong, catTag);
          if (previewText) li.append(prev);
          list.appendChild(li);
        }
        details.appendChild(list);
        card.appendChild(details);
      }

      const actions = document.createElement("div");
      actions.className = "addon-actions";
      const delBtn = addonButton("Eliminar", async () => {
        const res = await fetch(`/api/packs/${encodeURIComponent(pack.id)}`, { method: "DELETE" });
        const payload = await res.json().catch(() => ({}));
        if (!res.ok) {
          setAddonsStatus(payload.error || "No se pudo eliminar el pack", true);
          return;
        }
        setAddonsStatus(`Pack eliminado: ${pack.name || pack.id}`);
        window.dispatchEvent(new CustomEvent("waifu:packs-changed"));
        await loadAddons();
      });
      delBtn.className = "danger";
      actions.appendChild(delBtn);
      card.appendChild(actions);

      box.appendChild(card);
    }

    for (const item of items) {
      const card = document.createElement("article");
      card.className = "addon-card";
      const title = document.createElement("h3");
      title.textContent = `${item.name || item.id} v${item.version || "?"}`;
      const meta = document.createElement("p");
      meta.className = "field-hint";
      meta.textContent = `${item.id} · ${item.enabled ? "activo" : "desactivado"}${item.reason ? ` · ${item.reason}` : ""}`;
      const actions = document.createElement("div");
      actions.className = "addon-actions";
      if (item.valid) {
        actions.appendChild(
          addonButton(item.enabled ? "Desactivar" : "Activar", async () => {
            const endpoint = item.enabled ? "disable" : "enable";
            const res = await fetch(`/api/addons/${encodeURIComponent(item.id)}/${endpoint}`, { method: "POST" });
            const payload = await res.json().catch(() => ({}));
            if (!res.ok) {
              setAddonsStatus(payload.error || "No se pudo cambiar el addon", true);
              return;
            }
            setAddonsStatus(`${item.id}: ${endpoint === "enable" ? "activo" : "desactivado"}`);
            await loadAddons();
          })
        );
      }
      card.append(title, meta, actions);
      box.appendChild(card);
    }
  } catch (error) {
    setAddonsStatus(error.message, true);
  }
}

async function importAddon() {
  const input = document.getElementById("addon-file");
  const button = document.getElementById("btn-addon-import");
  const file = input?.files?.[0];
  if (!file) {
    setAddonsStatus("Selecciona un .zip", true);
    return;
  }
  const form = file;
  setAddonsStatus("Importando…");
  try {
    const response = await fetch("/api/addons/import", {
      method: "POST",
      headers: { "Content-Type": "application/zip" },
      body: form,
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      const errMsg = String(payload.error || "");
      if (response.status === 400 && errMsg.toLowerCase().includes("addon.json")) {
        const packRes = await fetch("/api/packs/import", {
          method: "POST",
          headers: { "Content-Type": "application/zip" },
          body: form,
        });
        const packPayload = await packRes.json().catch(() => ({}));
        if (!packRes.ok) {
          setAddonsStatus(packPayload.error || "El ZIP no contiene addon.json ni pack.json válido", true);
          return;
        }
        input.value = "";
        if (button) button.disabled = true;
        setAddonsStatus(`Pack instalado: ${packPayload.pack?.name || packPayload.pack?.id || ""}`);
        window.dispatchEvent(new CustomEvent("waifu:packs-changed"));
        await loadAddons();
        return;
      }
      setAddonsStatus(errMsg || "Import fallido", true);
      return;
    }
    input.value = "";
    if (button) button.disabled = true;
    setAddonsStatus(`Instalado desactivado: ${payload.addon?.id || ""}`);
    await loadAddons();
  } catch (error) {
    setAddonsStatus(error.message, true);
  }
}

export function initAddons() {
  const input = document.getElementById("addon-file");
  const button = document.getElementById("btn-addon-import");
  if (!input || !button) return;
  input.addEventListener("change", () => {
    button.disabled = !input.files?.length;
  });
  button.addEventListener("click", importAddon);
  if (!addonsLoaded) {
    addonsLoaded = true;
    loadAddons();
  }
}

export { loadAddons };
