// WaifuStudio — Header Global: Recarga Universal, Selector de Idioma y Tema Claro/Oscuro (M18-01, M18-02, C-13)
// Qué hace: controla #btn-universal-reload, #btn-language-selector y #btn-theme-toggle en el topbar.
// Qué no hace: no maneja navegación principal de pestañas.

import { $, on } from "../dom.js";
import { loadEditorGallery, loadEditorStatus } from "../tabs/editor.js";
import { loadUpscaleGallery, applyUpscaleKind } from "../tabs/upscaler.js";
import { applyLanguage, getCurrentLang, isSupportedLang, translateText } from "../i18n.js";

const STORAGE_LANG_KEY = "waifu_lang";
export const THEME_KEY = "waifu.theme";
const THEME_LEGACY_KEY = "waifu_theme";

/**
 * Sincroniza icono y atributos ARIA/título de accesibilidad en #btn-theme-toggle.
 * @param {"light"|"dark"} theme
 */
export function syncThemeUI(theme) {
  const isLight = theme === "light";
  const btn = $("btn-theme-toggle");
  if (btn) {
    btn.setAttribute("aria-pressed", isLight ? "true" : "false");
    const label = isLight ? "Cambiar a tema oscuro" : "Cambiar a tema claro";
    btn.setAttribute("aria-label", label);
    btn.setAttribute("title", label);
  }

  const icon = $("theme-toggle-icon");
  if (icon) {
    icon.classList.toggle("is-light", isLight);
  }
}

/**
 * Aplica el tema activo, persistencia en localStorage y metadatos.
 * @param {"light"|"dark"} theme
 */
export function applyTheme(theme) {
  const value = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = value;

  try {
    localStorage.setItem(THEME_KEY, value);
  } catch (_) {}

  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) {
    meta.setAttribute("content", value === "light" ? "#f6f7fb" : "#14151a");
  }

  syncThemeUI(value);

  window.dispatchEvent(
    new CustomEvent("waifu:theme-changed", { detail: { theme: value } })
  );
}

/**
 * Inicializa el interruptor #btn-theme-toggle con persistencia, ARIA y sincronía.
 */
export function initThemeToggle() {
  const button = $("btn-theme-toggle");
  if (!button) return;

  // Restaurar estado inicial
  let saved = null;
  try {
    saved = localStorage.getItem(THEME_KEY) || localStorage.getItem(THEME_LEGACY_KEY);
  } catch (_) {}

  if (saved !== "light" && saved !== "dark") {
    saved = document.documentElement.dataset.theme === "light" ? "light" : "dark";
  }
  applyTheme(saved);

  // Observador de cambios en dataset.theme para mantener ARIA e icono sincronizados
  if (!button.dataset.themeObserved) {
    button.dataset.themeObserved = "true";
    if (typeof MutationObserver !== "undefined") {
      const observer = new MutationObserver((mutations) => {
        for (const m of mutations) {
          if (m.type === "attributes" && m.attributeName === "data-theme") {
            const current = document.documentElement.dataset.theme === "light" ? "light" : "dark";
            syncThemeUI(current);
          }
        }
      });
      observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    }
  }

  // Prevenir handlers duplicados
  if (button.dataset.themeBound) return;
  button.dataset.themeBound = "true";

  button.addEventListener("click", () => {
    const prevTheme = document.documentElement.dataset.theme === "light" ? "light" : "dark";
    setTimeout(() => {
      const currentTheme = document.documentElement.dataset.theme === "light" ? "light" : "dark";
      if (currentTheme === prevTheme) {
        // Ningún otro handler alternó el tema, lo alternamos aquí
        const next = prevTheme === "light" ? "dark" : "light";
        applyTheme(next);
      } else {
        // Otro listener (ej. theme.js) ya alternó data-theme, asegurar persistencia y UI
        syncThemeUI(currentTheme);
        try { localStorage.setItem(THEME_KEY, currentTheme); } catch (_) {}
      }
    }, 0);
  });
}

export function getActiveTab() {
  const tabs = ["image", "video", "editor", "audio", "oc", "timeline", "upscaler", "gallery", "guide", "addons", "test"];
  for (const t of tabs) {
    const el = $(`panel-${t}`);
    if (el && el.classList.contains("active")) {
      return t;
    }
  }
  return "image";
}

export function triggerActiveTabReload() {
  const activeTab = getActiveTab();
  const reloadBtn = $("btn-universal-reload");
  if (reloadBtn) {
    reloadBtn.classList.add("spin");
    setTimeout(() => reloadBtn.classList.remove("spin"), 600);
  }

  switch (activeTab) {
    case "image": {
      const localBtn = $("btn-reload");
      if (localBtn) localBtn.click();
      break;
    }
    case "video": {
      const localBtn = $("btn-video-reload");
      if (localBtn) localBtn.click();
      break;
    }
    case "editor": {
      try {
        loadEditorStatus();
        loadEditorGallery(1);
      } catch (err) {
        console.warn("Editor reload error:", err);
      }
      break;
    }
    case "upscaler": {
      try {
        applyUpscaleKind();
        loadUpscaleGallery(1);
      } catch (err) {
        console.warn("Upscaler reload error:", err);
      }
      break;
    }
    case "gallery": {
      const galleryRefresh = $("btn-gallery-refresh");
      if (galleryRefresh) galleryRefresh.click();
      break;
    }
    case "test": {
      const event = new CustomEvent("waifu:test-reload");
      window.dispatchEvent(event);
      break;
    }
    default:
      break;
  }
}

export function initLanguageSelector() {
  const langBtn = $("btn-language-selector");
  const dropdown = $("language-dropdown");
  const label = $("lang-current-label");
  if (!langBtn || !dropdown) return;
  if (langBtn.dataset.langBound === "1") return;
  langBtn.dataset.langBound = "1";

  const currentLang = getCurrentLang();
  if (label) label.textContent = currentLang.toUpperCase();

  const options = dropdown.querySelectorAll(".lang-option");
  options.forEach((opt) => {
    opt.classList.toggle("active", opt.dataset.lang === currentLang);
    opt.addEventListener("click", (e) => {
      e.stopPropagation();
      const lang = isSupportedLang(opt.dataset.lang) ? opt.dataset.lang : getCurrentLang();
      localStorage.setItem(STORAGE_LANG_KEY, lang);
      if (label) label.textContent = lang.toUpperCase();
      options.forEach((o) => o.classList.toggle("active", o === opt));
      dropdown.classList.add("hidden");
      applyLanguage(lang);
      window.dispatchEvent(
        new CustomEvent("waifu:language-changed", { detail: { lang } })
      );
      window.dispatchEvent(
        new CustomEvent("waifu:languagechange", { detail: { lang } })
      );
    });
  });

  langBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    dropdown.classList.toggle("hidden");
  });

  document.addEventListener("click", (e) => {
    if (!dropdown.contains(e.target) && !langBtn.contains(e.target)) {
      dropdown.classList.add("hidden");
    }
  });
}

function initMoreMenu() {
  const btn = $("btn-topbar-more");
  const menu = $("topbar-more-menu");
  if (!btn || !menu) return;

  const close = () => {
    menu.classList.add("hidden");
    btn.setAttribute("aria-expanded", "false");
  };

  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const isHidden = menu.classList.toggle("hidden");
    btn.setAttribute("aria-expanded", isHidden ? "false" : "true");
  });

  menu.querySelectorAll("#tab-addons, #btn-check-update, #tab-guide, #btn-replay-tour, #btn-social, #btn-universal-reload").forEach((item) => {
    item.addEventListener("click", () => close());
  });

  document.addEventListener("click", (e) => {
    if (!menu.contains(e.target) && !btn.contains(e.target)) close();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") close();
  });
}

function initShutdown() {
  const button = $("btn-shutdown");
  const status = $("shutdown-status");
  if (!button || !status || button.dataset.shutdownBound) return;
  button.dataset.shutdownBound = "1";

  function feedback(message, isError = false) {
    status.dataset.i18nSource = message;
    status.textContent = translateText(message);
    status.classList.toggle("is-error", isError);
    status.scrollIntoView({ block: "nearest" });
  }

  button.addEventListener("click", async () => {
    if (button.disabled) return;
    const question = "¿Cerrar WaifuStudio? Se detendrán el motor y el asistente locales. Guarda tus cambios antes de continuar. Los servicios en la nube seguirán activos.";
    if (!window.confirm(translateText(question))) return;
    button.disabled = true;
    feedback("Solicitando el cierre…");
    const failure = "No se pudo confirmar el cierre. Comprueba si WaifuStudio sigue activo.";
    try {
      const response = await fetch("/api/shutdown", {
        method: "POST",
        mode: "same-origin",
        redirect: "error",
        headers: { "X-Waifu-Action": "shutdown" },
      });
      if (response.status === 202 && (await response.json())?.ok === true) {
        // Mantener el aviso visible aunque se cierre el menú.
        document.body.appendChild(status);
        feedback("Cierre aceptado. Ya puedes cerrar esta pestaña.");
        return;
      }
      if (response.status === 409) {
        feedback("WaifuStudio está ocupado. Termina o cancela los trabajos, incluidos los que están en pausa, y espera a que finalicen las descargas y otras operaciones.", true);
      } else if (response.status === 403) {
        feedback("Solo puedes cerrar WaifuStudio desde este equipo con acceso local.", true);
      } else {
        feedback(failure, true);
      }
    } catch {
      feedback(failure, true);
    }
    button.disabled = false;
  });
}

function initUpdateChecker() {
  const openBtn = $("btn-check-update");
  const modal = $("update-modal");
  const closeBtn = $("btn-update-modal-close");
  const summaryEl = $("update-check-summary");
  const recheckBtn = $("btn-update-recheck");
  const applyGitBtn = $("btn-update-apply-git");
  const dropzone = $("update-zip-dropzone");
  const fileInput = $("update-zip-file");
  const zipNameEl = $("update-zip-name");
  const applyZipBtn = $("btn-update-apply-zip");
  const feedbackEl = $("update-modal-feedback");
  if (!openBtn || !modal || openBtn.dataset.updateBound === "1") return;
  openBtn.dataset.updateBound = "1";

  let pendingZipUrl = "";
  let selectedZipFile = null;
  let busy = false;

  const setFeedback = (text, isError = false) => {
    if (!feedbackEl) return;
    feedbackEl.textContent = text || "";
    feedbackEl.classList.toggle("is-error", Boolean(isError));
  };

  const setSelectedZip = (file) => {
    if (!file) {
      selectedZipFile = null;
      if (zipNameEl) zipNameEl.textContent = "Ningún archivo seleccionado";
      if (applyZipBtn) applyZipBtn.disabled = true;
      return;
    }
    if (!String(file.name || "").toLowerCase().endsWith(".zip")) {
      setFeedback("Selecciona un archivo con extensión .zip", true);
      return;
    }
    selectedZipFile = file;
    const sizeLabel = file.size >= 1024 * 1024
      ? `${(file.size / (1024 * 1024)).toFixed(2)} MB`
      : `${Math.max(1, Math.round(file.size / 1024))} KB`;
    if (zipNameEl) zipNameEl.textContent = `${file.name} (${sizeLabel})`;
    if (applyZipBtn) applyZipBtn.disabled = false;
    setFeedback("");
  };

  const runCheck = async () => {
    if (summaryEl) summaryEl.textContent = "Comprobando versión en GitHub…";
    if (recheckBtn) recheckBtn.disabled = true;
    if (applyGitBtn) applyGitBtn.classList.add("hidden");
    try {
      const res = await fetch("/api/update/check", { cache: "no-store" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) {
        if (summaryEl) summaryEl.textContent = data.error || "No se pudo comprobar actualizaciones en GitHub.";
        return;
      }
      pendingZipUrl = data.zipball_url || "";
      if (data.update_available) {
        if (summaryEl) {
          summaryEl.textContent = `Nueva versión disponible: ${data.latest} (actual: v${data.current} · modo ${data.install_kind}).`;
        }
        if (applyGitBtn) applyGitBtn.classList.remove("hidden");
      } else {
        if (summaryEl) {
          summaryEl.textContent = `Estás al día: v${data.current} (última en GitHub: ${data.latest} · modo ${data.install_kind}).`;
        }
      }
    } catch (err) {
      if (summaryEl) summaryEl.textContent = err?.message || "Error comprobando actualizaciones.";
    } finally {
      if (recheckBtn) recheckBtn.disabled = false;
    }
  };

  const closeModal = () => {
    modal.classList.add("hidden");
  };

  openBtn.addEventListener("click", () => {
    modal.classList.remove("hidden");
    setFeedback("");
    runCheck();
  });

  closeBtn?.addEventListener("click", closeModal);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.classList.contains("hidden")) closeModal();
  });

  recheckBtn?.addEventListener("click", () => {
    setFeedback("");
    runCheck();
  });

  applyGitBtn?.addEventListener("click", async () => {
    if (busy) return;
    busy = true;
    applyGitBtn.disabled = true;
    setFeedback("Creando respaldo de data/ y descargando actualización…");
    try {
      const res = await fetch("/api/update/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ zipball_url: pendingZipUrl }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) {
        setFeedback(data.error || "No se pudo aplicar la actualización.", true);
        return;
      }
      setFeedback(`${data.message || "Actualización aplicada."} Respaldo: ${data.backup_dir || "data/backups/"}. Reinicia WaifuStudio para aplicar los cambios.`);
    } catch (err) {
      setFeedback(err?.message || "Error de red al actualizar.", true);
    } finally {
      busy = false;
      applyGitBtn.disabled = false;
    }
  });

  if (dropzone && fileInput) {
    dropzone.addEventListener("click", () => fileInput.click());
    dropzone.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        fileInput.click();
      }
    });
    fileInput.addEventListener("change", () => {
      setSelectedZip(fileInput.files?.[0] || null);
    });
    dropzone.addEventListener("dragenter", (e) => {
      e.preventDefault();
      dropzone.classList.add("is-dragover");
    });
    dropzone.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropzone.classList.add("is-dragover");
    });
    dropzone.addEventListener("dragleave", (e) => {
      if (!dropzone.contains(e.relatedTarget)) {
        dropzone.classList.remove("is-dragover");
      }
    });
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.classList.remove("is-dragover");
      const dropped = e.dataTransfer?.files?.[0] || null;
      if (dropped) setSelectedZip(dropped);
    });
  }

  applyZipBtn?.addEventListener("click", async () => {
    if (busy || !selectedZipFile) return;
    busy = true;
    applyZipBtn.disabled = true;
    setFeedback("Creando respaldo de data/ y extrayendo ZIP…");
    try {
      const res = await fetch("/api/update/apply_zip", {
        method: "POST",
        headers: { "Content-Type": "application/zip" },
        body: selectedZipFile,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) {
        setFeedback(data.error || "No se pudo aplicar el ZIP.", true);
        applyZipBtn.disabled = false;
        return;
      }
      if (fileInput) fileInput.value = "";
      setSelectedZip(null);
      setFeedback(`Actualización ZIP aplicada (${data.files_updated ?? 0} archivos). Respaldo: ${data.backup_dir || "data/backups/"}. Reinicia WaifuStudio para aplicar los cambios.`);
    } catch (err) {
      setFeedback(err?.message || "Error subiendo el archivo ZIP.", true);
      applyZipBtn.disabled = false;
    } finally {
      busy = false;
    }
  });
}

export function initHeader() {
  initMoreMenu();
  initShutdown();
  initUpdateChecker();
  const reloadBtn = $("btn-universal-reload");
  if (reloadBtn) {
    reloadBtn.addEventListener("click", () => triggerActiveTabReload());
  }
  initThemeToggle();
  initLanguageSelector();
}
