// Designación diaria · tabla de tareas.
// Lo azul se guarda al salir de la casilla, sin botón Guardar. El servidor regresa
// la tabla, las tarjetas y la carga por persona ya recalculadas (mismas reglas que la impresión).
(function () {
    "use strict";

    const script = document.currentScript;
    const CFG = script ? script.dataset : {};

    function url(plantilla, id) {
        return plantilla.replace(/\/0\/(?=[^/]*\/?$)/, `/${id}/`);
    }

    function post(direccion, datos) {
        const cuerpo = new URLSearchParams(datos);
        cuerpo.append("orden", CFG.orden || "urgencia");
        return fetch(direccion, {
            method: "POST",
            headers: {
                "X-CSRFToken": CFG.csrf,
                "X-Requested-With": "XMLHttpRequest",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            body: cuerpo,
        }).then(function (r) {
            return r.json().catch(function () { return { ok: false, error: "No se pudo guardar." }; });
        });
    }
    // Solo cambia los renglones que el servidor regresó distintos: la tabla no parpadea,
    // no se pierde la casilla en la que vas. Si cambió la forma (grupos, renglones), se pinta toda.
    function actualizarFilas(cuerpo, html) {
        const nuevo = document.createElement("tbody");
        nuevo.innerHTML = html;
        const clave = (tr) => (tr.dataset.id ? `id:${tr.dataset.id}` : `g:${tr.dataset.grupo}`);
        const actuales = new Map(Array.from(cuerpo.rows).map((tr) => [clave(tr), tr]));
        const filas = Array.from(nuevo.rows);
        const misma = filas.length === cuerpo.rows.length && filas.every((tr) => {
            const viejo = actuales.get(clave(tr));
            return viejo && viejo.dataset.grupo === tr.dataset.grupo;
        });
        if (!misma) { cuerpo.innerHTML = html; return; }
        filas.forEach((tr) => {
            const viejo = actuales.get(clave(tr));
            if (viejo.innerHTML !== tr.innerHTML || viejo.className !== tr.className || viejo.dataset.hecho !== tr.dataset.hecho) {
                viejo.replaceWith(tr);
            }
        });
    }
    // ---------------------------------------------------------------- recargar fragmentos
    // Firma de lo que se ve: el refresco automático la manda y, si nada cambió, el servidor no rearma la tabla
    let firma = CFG.firma || "";

    function aplicarFragmentos(datos, foco) {
        if (datos.firma) firma = datos.firma;
        const cuerpo = document.getElementById("tablaItemsBody");
        if (datos.tabla !== undefined && cuerpo) actualizarFilas(cuerpo, datos.tabla);
        // Tarjetas y los dos paneles de carga (Asignada y Avance) se reemplazan enteros
        Object.entries({ tarjetas: "zonaTarjetas", carga: "zonaCarga", avance: "zonaAvance" }).forEach(function ([clave, id]) {
            const zona = document.getElementById(id);
            if (datos[clave] !== undefined && zona) zona.innerHTML = datos[clave];
        });
        filtrar();
        if (foco) {
            const fila = document.querySelector(`tr[data-id="${foco.id}"]`);
            const campo = fila && fila.querySelector(`[data-campo="${foco.campo}"]`);
            if (campo) campo.focus();
        }
    }

    function mostrarError(control, mensaje) {
        if (control && control.dataset.original !== undefined) {
            if (control.type === "checkbox") control.checked = control.dataset.original === "1";
            else control.value = control.dataset.original;
        }
        window.alert(mensaje || "No se pudo guardar.");
    }

    // ---------------------------------------------------------------- guardar un campo
    function recordar(control) {
        if (control.dataset.original === undefined) {
            control.dataset.original = control.type === "checkbox" ? (control.checked ? "1" : "0") : control.value;
        }
    }

    const porGuardar = new Set();   // casillas cambiadas con las flechitas que aún no se mandan

    function guardarCampo(control) {
        window.clearTimeout(control.espera);
        porGuardar.delete(control);
        const fila = control.closest("tr[data-id]");
        if (!fila || control.dataset.original === undefined || control.value === control.dataset.original) return;
        const id = fila.dataset.id;
        const campo = control.dataset.campo;
        control.disabled = true;
        // Si el usuario ya pasó a otra casilla, se le regresa el foco ahí después de recargar
        const siguiente = document.activeElement && document.activeElement.closest("tr[data-id]")
            ? { id: document.activeElement.closest("tr[data-id]").dataset.id, campo: document.activeElement.dataset.campo }
            : null;
        post(url(CFG.urlCampo, id), { campo: campo, valor: control.value })
            .then(function (datos) {
                control.disabled = false;
                if (!datos.ok) { mostrarError(control, datos.error); return; }
                aplicarFragmentos(datos, siguiente);
            })
            .catch(function () { control.disabled = false; mostrarError(control); });
    }

    // Avisa, no bloquea (A5, 09-dic). Mi lista usa el mismo texto.
    const AVISO_ESPERA = "El paso anterior no está terminado. ¿Seguro que quieres palomear esta tarea?";

    function palomear(control) {
        const fila = control.closest("tr[data-id]");
        if (control.checked && fila.dataset.espera === "1" && !window.confirm(AVISO_ESPERA)) {
            control.checked = false;
            return;
        }
        control.disabled = true;
        post(url(CFG.urlCheck, fila.dataset.id), {})
            .then(function (datos) {
                if (!datos.ok) { control.disabled = false; mostrarError(control, datos.error); return; }
                aplicarFragmentos(datos);
            })
            .catch(function () { control.disabled = false; mostrarError(control); });
    }

    document.addEventListener("focusin", function (e) {
        if (e.target.matches(".js-campo, .js-check")) recordar(e.target);
    });
    document.addEventListener("change", function (e) {
        if (e.target.matches(".js-check")) { palomear(e.target); return; }
        if (e.target.matches("select.js-campo")) guardarCampo(e.target);
        // Flechitas ▲▼ de Hechas y Cant: se guarda sola al dejar de picar (antes esperaba a salir
        // de la casilla y la carga por persona no se llenaba)
        if (e.target.matches("input[type=number].js-campo")) {
            const control = e.target;
            // Algunos navegadores no le dan el foco al picar la flecha: lo de antes es lo que mandó el servidor
            if (control.dataset.original === undefined) control.dataset.original = control.defaultValue;
            window.clearTimeout(control.espera);
            porGuardar.add(control);
            control.espera = window.setTimeout(function () { guardarCampo(control); }, 500);
        }
    });
    document.addEventListener("focusout", function (e) {
        if (e.target.matches("input.js-campo")) guardarCampo(e.target);
    });
    document.addEventListener("keydown", function (e) {
        if (e.key === "Enter" && e.target.matches("input.js-campo")) { e.preventDefault(); e.target.blur(); }
        if (e.key === "Escape" && e.target.matches("input.js-campo") && e.target.dataset.original !== undefined) {
            e.target.value = e.target.dataset.original;
            e.target.blur();
        }
    });

    // ---------------------------------------------------------------- buscar y ocultar palomeadas (solo vista)
    function sinAcentos(texto) {
        return String(texto || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
    }

    // Grupos escondidos con clic en su franja; se recuerdan al recargar (Control 25-nov, punto 13)
    const tabla = document.querySelector('table[data-tabla="designacion"]');
    let escondidos = new Set();
    try { escondidos = new Set(JSON.parse(sessionStorage.getItem("designacion-escondidos")) || []); } catch (e) { /* sin memoria */ }

    function filtrar() {
        const buscador = document.getElementById("buscarTareas");
        const ocultar = document.getElementById("ocultarPalomeadas");
        const texto = sinAcentos(buscador ? buscador.value.trim() : "");
        const ordenada = tabla && tabla.classList.contains("esta-ordenada");   // ordenada con clic: sin franjas
        let visibles = 0;
        document.querySelectorAll("#tablaItemsBody tr[data-id]").forEach(function (tr) {
            const coincide = (!texto || tr.dataset.buscar.indexOf(texto) >= 0) && !(ocultar && ocultar.checked && tr.dataset.hecho === "1");
            tr.dataset.coincide = coincide ? "1" : "0";
            tr.hidden = !coincide || (!ordenada && escondidos.has(tr.dataset.grupo));
            if (!tr.hidden) visibles += 1;
        });
        document.querySelectorAll("#tablaItemsBody tr[data-franja]").forEach(function (franja) {
            const filas = Array.from(document.querySelectorAll(`#tablaItemsBody tr[data-id][data-grupo="${franja.dataset.grupo}"]`));
            const coinciden = filas.filter(function (tr) { return tr.dataset.coincide === "1"; }).length;
            const hechas = filas.filter(function (tr) { return tr.dataset.hecho === "1"; }).length;
            const cerrada = escondidos.has(franja.dataset.grupo);
            const tareas = function (n) { return `${n} tarea${n === 1 ? "" : "s"}`; };
            franja.hidden = !coinciden;
            franja.classList.toggle("is-cerrada", cerrada);
            franja.setAttribute("aria-expanded", String(!cerrada));
            const conteo = franja.querySelector(".franja-conteo");
            if (conteo) {
                conteo.textContent = cerrada ? `${tareas(coinciden)} escondida${coinciden === 1 ? "" : "s"}`
                    : coinciden === filas.length ? `${hechas} de ${tareas(filas.length)}`
                    : `mostrando ${coinciden} de ${filas.length} tareas`;
            }
        });
        const conteo = document.getElementById("conteoVisible");
        if (conteo) {
            const total = document.querySelectorAll("#tablaItemsBody tr[data-id]").length;
            conteo.textContent = visibles === total ? `${total} tareas` : `${visibles} de ${total} tareas a la vista`;
        }
    }

    function alternarGrupo(franja) {
        const grupo = franja.dataset.grupo;
        if (escondidos.has(grupo)) escondidos.delete(grupo); else escondidos.add(grupo);
        try { sessionStorage.setItem("designacion-escondidos", JSON.stringify(Array.from(escondidos))); } catch (e) { /* sin memoria */ }
        filtrar();
    }
    const cuerpoTabla = document.getElementById("tablaItemsBody");
    if (cuerpoTabla) {
        cuerpoTabla.addEventListener("click", function (e) {
            const franja = e.target.closest("tr[data-franja]");
            if (franja && !e.target.closest("a, button, input, select")) alternarGrupo(franja);
        });
        cuerpoTabla.addEventListener("keydown", function (e) {
            if ((e.key === "Enter" || e.key === " ") && e.target.matches("tr[data-franja]")) { e.preventDefault(); alternarGrupo(e.target); }
        });
    }
    if (tabla) tabla.addEventListener("tabla:ordenada", filtrar);

    ["buscarTareas", "ocultarPalomeadas"].forEach(function (id) {
        const el = document.getElementById(id);
        if (el) el.addEventListener("input", filtrar);
        if (el) el.addEventListener("change", filtrar);
    });

    // ---------------------------------------------------------------- tareas marcadas
    function marcadas() {
        return Array.from(document.querySelectorAll(".item-select-check:checked")).filter(function (cb) {
            return !cb.closest("tr").hidden;
        });
    }

    window.toggleSelectAllItems = function (maestra) {
        document.querySelectorAll("#tablaItemsBody tr[data-id]").forEach(function (tr) {
            const cb = tr.querySelector(".item-select-check");
            if (cb && !tr.hidden) cb.checked = maestra.checked;
        });
    };

    function enviarSeleccion(accion, extra) {
        const form = document.getElementById("formSeleccion");
        form.querySelectorAll("input[name=item_ids]").forEach(function (el) { el.remove(); });
        marcadas().forEach(function (cb) {
            const oculto = document.createElement("input");
            oculto.type = "hidden";
            oculto.name = "item_ids";
            oculto.value = cb.value;
            form.appendChild(oculto);
        });
        Object.keys(extra || {}).forEach(function (k) { form.querySelector(`[name=${k}]`).value = extra[k]; });
        form.action = accion;
        form.submit();
    }

    function hayMarcadas() {
        const n = marcadas().length;
        if (!n) window.alert("Marca al menos una tarea con la casilla de la izquierda.");
        return n;
    }

    // Borrar tareas: de 1 a 10 de un solo pedido, el aviso de siempre; más, o de varios pedidos,
    // una ventana que dice cuántas y de cuántos pedidos y pide escribir BORRAR (N4, 09-dic).
    const modalBorrar = document.getElementById("modalBorrar");
    const escribeBorrar = document.getElementById("escribeBorrar");
    const btnBorrar = document.getElementById("btnBorrar");
    const escribioBorrar = function () { return escribeBorrar.value.trim().toUpperCase() === "BORRAR"; };
    if (modalBorrar) {
        escribeBorrar.addEventListener("input", function () { btnBorrar.disabled = !escribioBorrar(); });
        escribeBorrar.addEventListener("keydown", function (e) {
            if (e.key !== "Enter") return;
            e.preventDefault();
            if (escribioBorrar()) btnBorrar.click();
        });
        btnBorrar.addEventListener("click", function () {
            if (escribioBorrar()) enviarSeleccion(CFG.urlQuitar, { confirmar: "BORRAR" });
        });
        modalBorrar.addEventListener("shown.bs.modal", function () { escribeBorrar.focus(); });
    }

    function plural(n, palabra) { return `${n} ${palabra}${n === 1 ? "" : "s"}`; }

    window.borrarMarcadas = function () {
        const filas = marcadas().map(function (cb) { return cb.closest("tr"); });
        if (!hayMarcadas()) return;
        const n = filas.length;
        const numeros = new Set(filas.map(function (tr) { return tr.dataset.pedido || "STOCK"; }));
        if (!modalBorrar || (n <= Number(CFG.borrarSinEscribir || 10) && numeros.size <= 1)) {
            if (window.confirm(`¿Borrar ${plural(n, "tarea")}? Se van a Borrados, de donde se pueden restaurar. Aquí tendrás 10 segundos para deshacer.`)) {
                enviarSeleccion(CFG.urlQuitar);
            }
            return;
        }
        const conStock = numeros.delete("STOCK");
        const todas = n === document.querySelectorAll("#tablaItemsBody tr[data-id]").length;
        document.getElementById("tituloBorrar").textContent = todas ? "Vas a borrar TODO el pizarrón" : `Vas a borrar ${plural(n, "tarea")}`;
        document.getElementById("resumenBorrar").textContent =
            `${plural(n, "tarea")} de ${plural(numeros.size, "pedido")}${conStock ? " y de Stock" : ""}.`;
        document.getElementById("consecuenciaBorrar").textContent = todas
            ? "Los pedidos se quedan sin ruta y la planta sin lista de trabajo."
            : "Esos pedidos se quedan sin esas tareas en su ruta.";
        btnBorrar.textContent = `Borrar ${plural(n, "tarea")}`;
        escribeBorrar.value = "";
        btnBorrar.disabled = true;
        bootstrap.Modal.getOrCreateInstance(modalBorrar).show();
    };

    window.pasarAManana = function () {
        if (hayMarcadas()) enviarSeleccion(CFG.urlManana);
    };

    window.abrirAsignar = function () {
        const n = hayMarcadas();
        if (!n) return;
        document.getElementById("cuantasAsignar").textContent = n;
        bootstrap.Modal.getOrCreateInstance(document.getElementById("modalAsignar")).show();
    };

    window.confirmarAsignar = function () {
        enviarSeleccion(CFG.urlAsignar, { quien: document.getElementById("quienAsignar").value });
    };

    // ---------------------------------------------------------------- Deshacer (10 s)
    const aviso = document.getElementById("avisoDeshacer");
    if (aviso) {
        let segundos = Number(aviso.dataset.segundos || 10);
        const contador = document.getElementById("segundosDeshacer");
        const reloj = window.setInterval(function () {
            segundos -= 1;
            if (contador) contador.textContent = Math.max(segundos, 0);
            if (segundos <= 0) { window.clearInterval(reloj); aviso.remove(); }
        }, 1000);
    }

    // ---------------------------------------------------------------- se actualiza sola
    // Lo que palomean o anotan los trabajadores desde «Mi lista» aparece sin recargar (cada 15 s
    // y al regresar a la pestaña). No interrumpe: espera si estás escribiendo, con tareas marcadas o con una ventana abierta.
    function ocupado() {
        const activo = document.activeElement;
        return Boolean((activo && activo.matches(".js-campo")) || porGuardar.size
            || document.querySelector(".modal.show, .dropdown-menu.show, .item-select-check:checked"));
    }
    function refrescar() {
        if (!CFG.urlActualizar || document.hidden || ocupado()) return;
        const consulta = new URLSearchParams({ orden: CFG.orden || "urgencia", firma: firma });
        fetch(`${CFG.urlActualizar}?${consulta}`, {
            headers: { "X-Requested-With": "XMLHttpRequest" },
        })
            .then(function (r) { return r.ok && !r.redirected ? r.json() : null; })
            .then(function (datos) { if (datos && datos.ok && !datos.sin_cambios && !ocupado()) aplicarFragmentos(datos); })
            .catch(function () { /* sin red: lo intenta en la siguiente vuelta */ });
    }
    window.setInterval(refrescar, 15000);
    document.addEventListener("visibilitychange", function () { if (!document.hidden) refrescar(); });

    filtrar();
})();
