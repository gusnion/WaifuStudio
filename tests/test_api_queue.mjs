// Test unitario para BUG-QUEUE-01: verificación de recuperación de la cola ante fallos de red/polling
import assert from "node:assert/strict";

// Mock del entorno DOM/Browser mínimo para Node.js
const mockElement = (id) => ({
  id,
  classList: {
    toggle: () => {},
    add: () => {},
    remove: () => {},
  },
  style: {},
  disabled: false,
  textContent: "",
});

globalThis.window = {
  dispatchEvent: (event) => {
    window._events = window._events || [];
    window._events.push(event);
  },
  _events: [],
};

globalThis.document = {
  getElementById: (id) => mockElement(id),
  createElement: (tag) => mockElement(tag),
  addEventListener: () => {},
};

globalThis.CustomEvent = class CustomEvent {
  constructor(type, init = {}) {
    this.type = type;
    this.detail = init.detail || {};
  }
};

const { state } = await import("../static/js/state.js");
const { api, enqueueJobs, pollJob } = await import("../static/js/api.js");
const { setCurrentLang } = await import("../static/js/i18n-core.js");

console.log("=== Ejecutando pruebas unitarias de recuperación de cola frontend (BUG-QUEUE-01) ===");

// Test 1: Fallo en polling (HTTP 404 o caída de red) no deja jobQueueRunning=true permanentemente y pasa objeto completo a onDone
{
  state.jobQueue = [];
  state.jobQueueRunning = false;
  state.busy = false;
  state.activeJobsCount = 0;

  // Mock global fetch que rechaza simulando caída de servidor
  globalThis.fetch = async () => {
    return {
      ok: false,
      status: 404,
      json: async () => ({ error: "job no encontrado" }),
    };
  };

  let statusUpdates = [];
  const statusFn = (msg, isErr) => {
    statusUpdates.push({ msg, isErr });
  };

  let onDoneCalled = false;
  let errorJobReceived = null;
  const onDone = async (job) => {
    onDoneCalled = true;
    errorJobReceived = job;
    assert.equal(job.status, "error");
  };

  await enqueueJobs(["job-falla-1"], { statusFn, onDone, manageCancel: false });

  // Dar tiempo al IIFE asíncrono para procesar y agotar el job
  await new Promise((resolve) => setTimeout(resolve, 1200));

  assert.equal(state.jobQueueRunning, false, "jobQueueRunning debe volver a false");
  assert.equal(state.busy, false, "state.busy debe volver a false");
  assert.equal(state.activeJobsCount, 0, "activeJobsCount debe ser 0");
  assert.ok(onDoneCalled, "onDone debe haber sido invocado con status=error");
  assert.ok(errorJobReceived, "onDone debe recibir el objeto de error");
  assert.equal(errorJobReceived.jobId, "job-falla-1", "jobId debe coincidir con el trabajo");
  assert.equal(errorJobReceived.gen_id, "job-falla-1", "gen_id debe coincidir con jobId");
  assert.deepEqual(errorJobReceived.outputs, [], "outputs debe ser arreglo vacio");
  assert.deepEqual(errorJobReceived.params, {}, "params debe ser objeto vacio");
  assert.ok(
    statusUpdates.some((u) => u.isErr && u.msg.includes("Error")),
    "Debe haberse reportado el error al usuario vía statusFn"
  );
  console.log("✔ Test 1: Fallo de polling limpia el estado y pasa objeto completo a onDone");
}

// Test 2: Múltiples jobs en cola: si el primero falla, el segundo continúa y se procesa
{
  state.jobQueue = [];
  state.jobQueueRunning = false;
  state.busy = false;
  state.activeJobsCount = 0;

  let processed = [];

  globalThis.fetch = async (url) => {
    if (url.includes("job-fail")) {
      return {
        ok: false,
        status: 500,
        json: async () => ({ error: "error interno ComfyUI" }),
      };
    }
    // job-success
    return {
      ok: true,
      status: 200,
      json: async () => ({ status: "done", outputs: [{ name: "result.png" }] }),
    };
  };

  await enqueueJobs(
    ["job-fail", "job-success"],
    {
      statusFn: () => {},
      onDone: async (job) => {
        processed.push(job.status);
      },
      manageCancel: false,
    }
  );

  // Esperar procesamiento de ambos jobs (1s por iteración de pollJob)
  await new Promise((resolve) => setTimeout(resolve, 2500));

  assert.deepEqual(processed, ["error", "done"], "Ambos jobs deben haberse procesado secuencialmente");
  assert.equal(state.jobQueueRunning, false, "jobQueueRunning debe ser false al terminar todos los jobs");
  assert.equal(state.busy, false, "state.busy debe ser false");
  console.log("✔ Test 2: El segundo job se procesa normalmente tras fallo del primero");
}

// Test 3: Tras un fallo anterior, un nuevo enqueueJobs posterior arranca la cola sin recargar página
{
  assert.equal(state.jobQueueRunning, false, "La cola debe estar libre para nuevos envíos");

  let thirdJobDone = false;
  globalThis.fetch = async () => {
    return {
      ok: true,
      status: 200,
      json: async () => ({ status: "done", outputs: [] }),
    };
  };

  await enqueueJobs(["job-nuevo"], {
    statusFn: () => {},
    onDone: async () => {
      thirdJobDone = true;
    },
    manageCancel: false,
  });

  await new Promise((resolve) => setTimeout(resolve, 1500));

  assert.ok(thirdJobDone, "El nuevo trabajo posterior debe completarse exitosamente");
  assert.equal(state.jobQueueRunning, false);
  console.log("✔ Test 3: Nuevos envíos posteriores funcionan de inmediato sin recargar");
}

// Test 4: api() con timeoutMs corto rechaza con status=0 ante fetch que nunca resuelve
{
  globalThis.fetch = (_url, options = {}) => {
    return new Promise((_resolve, reject) => {
      if (options.signal) {
        options.signal.addEventListener("abort", () => {
          const err = new Error("The operation was aborted");
          err.name = "AbortError";
          reject(err);
        });
      }
      // Nunca resuelve por sí mismo
    });
  };

  let caughtError = null;
  try {
    await api("/api/jobs/colgado", { timeoutMs: 50 });
  } catch (err) {
    caughtError = err;
  }

  assert.ok(caughtError, "api() debe rechazar cuando expira timeoutMs");
  assert.equal(caughtError.name, "TimeoutError");
  assert.equal(caughtError.status, 0, "Error de timeout debe tener status 0");
  assert.ok(
    caughtError.message.includes("Tiempo de espera agotado") && caughtError.message.includes("50 ms"),
    "El mensaje de error debe indicar tiempo de espera agotado con los ms"
  );
  console.log("✔ Test 4: api() con timeoutMs rechaza con status=0 ante fetch colgado");
}

// Test 5: Fallo por timeout en polling permite que enqueueJobs continue con el siguiente trabajo y resetee flags
{
  state.jobQueue = [];
  state.jobQueueRunning = false;
  state.busy = false;
  state.activeJobsCount = 0;

  const processed = [];
  const doneJobs = [];

  globalThis.fetch = async (url, options = {}) => {
    if (url.includes("job-timeout")) {
      return new Promise((_resolve, reject) => {
        // Simular fallo de red / abort de timeout
        setTimeout(() => {
          const err = new Error("The operation was aborted");
          err.name = "AbortError";
          reject(err);
        }, 50);
      });
    }
    return {
      ok: true,
      status: 200,
      json: async () => ({ status: "done", outputs: [{ name: "ok.png" }] }),
    };
  };

  await enqueueJobs(
    ["job-timeout", "job-posterior"],
    {
      statusFn: () => {},
      onDone: async (job) => {
        processed.push(job.status);
        doneJobs.push(job);
      },
      manageCancel: false,
    }
  );

  // Esperar procesamiento de ambos jobs
  await new Promise((resolve) => setTimeout(resolve, 2500));

  assert.deepEqual(processed, ["error", "done"], "Ambos jobs deben haberse procesado en orden");
  assert.equal(doneJobs[0].jobId, "job-timeout");
  assert.equal(doneJobs[0].gen_id, "job-timeout");
  assert.deepEqual(doneJobs[0].outputs, []);
  assert.deepEqual(doneJobs[0].params, {});
  assert.equal(state.jobQueueRunning, false, "jobQueueRunning debe volver a false");
  assert.equal(state.busy, false, "state.busy debe volver a false");
  assert.equal(state.activeJobsCount, 0, "activeJobsCount debe ser 0");
  console.log("✔ Test 5: Timeout en polling procesa siguiente trabajo y resetea flags");
}

// Test 6: api() extrae `detail` de FastAPI en respuestas de error (HTTP 409) y mantiene status
{
  globalThis.fetch = async () => {
    return {
      ok: false,
      status: 409,
      json: async () => ({ detail: "motivo" }),
    };
  };

  let caughtError = null;
  try {
    await api("/api/test-conflict");
  } catch (err) {
    caughtError = err;
  }

  assert.ok(caughtError, "api() debe rechazar cuando response.ok es false");
  assert.equal(caughtError.status, 409, "El error debe mantener el status HTTP 409");
  assert.equal(caughtError.message, "motivo", "Error.message debe coincidir con data.detail");
  console.log("✔ Test 6: api() extrae detail de FastAPI en HTTP 409 y mantiene status");
}

// También puede vencer el plazo después de recibir la cabecera HTTP.
{
  setCurrentLang("en");
  globalThis.fetch = async (_url, { signal }) => ({
    ok: true,
    json: () => new Promise((_resolve, reject) => {
      signal.throwIfAborted();
      signal.addEventListener("abort", () => reject(signal.reason));
    }),
  });
  await assert.rejects(api("/api/jobs", { timeoutMs: 40 }), {
    name: "TimeoutError", message: "Request timed out (40 ms)", status: 0,
  });
  const caller = new AbortController();
  const request = api("/api/jobs", { timeoutMs: 5000, signal: caller.signal });
  caller.abort();
  await assert.rejects(request, { name: "AbortError" });
}

// La lectura agotada no debe completar el trabajo ni reenviar su generación.
{
  let calls = 0;
  const statuses = [];
  const results = [];
  globalThis.fetch = async (path, opts) => {
    assert.equal(path, "/api/jobs/slow");
    assert.equal(opts.method, undefined);
    if (++calls === 1) throw new DOMException("Timeout", "TimeoutError");
    return Response.json({ status: "done", outputs: [] });
  };
  await pollJob("slow", text => statuses.push(text), job => results.push(job.status), null, false);
  assert.equal(calls, 2);
  assert.equal(statuses[0], "The status check timed out. Retrying…");
  assert.deepEqual(results, ["done"]);
  calls = 0;
  globalThis.fetch = async () => {
    calls++;
    throw new DOMException("Timeout", "TimeoutError");
  };
  await pollJob("slow", text => statuses.push(text), job => results.push(job.status), null, false);
  assert.equal(calls, 3);
  assert.equal(statuses.at(-1), "Could not check the job status. Check the gallery.");
  assert.deepEqual(results, ["done"]);
}

console.log("=== TODOS LOS TESTS DE RECUPERACIÓN DE COLA PASARON EXITOSAMENTE ===");
