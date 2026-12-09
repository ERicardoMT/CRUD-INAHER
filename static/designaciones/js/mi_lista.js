// «Mi lista de hoy» (celular). Palomear, anotar piezas y deshacer sin recargar:
// el servidor regresa la lista ya recalculada (mismas reglas que Designación).
(function () {
    "use strict";

    const app = document.getElementById("miLista");
    if (!app) return;
    const CFG = app.dataset;
    let abierta = null;      // id de la tarea abierta
    // Piezas: cada toque cuenta. Lo que falta por guardar se recuerda por tarea y los envíos van
    // en fila, así el último toque siempre gana aunque la lista se vuelva a pintar a la mitad.
    const pendientes = {};   // id → piezas aún no guardadas
    const relojes = {};      // id → temporizador (espera a que dejen de tocar)
    let fila = Promise.resolve();

    function enFila(tarea) {
        const turno = fila.then(tarea);
        fila = turno.catch(function () { /* el error ya se avisó; la fila sigue */ });
        return turno;
    }

    function url(plantilla, id) {
        return plantilla.replace(/\/0\/(?=[^/]*\/?$)/, `/${id}/`);
    }

    function aviso(texto) {
        const caja = document.getElementById("mlAviso");
        caja.textContent = texto;
        caja.hidden = false;
        window.clearTimeout(aviso.t);
        aviso.t = window.setTimeout(function () { caja.hidden = true; }, 3500);
    }

    // La franja de cada grupo se pega justo debajo del encabezado fijo
    function medirEncabezado() {
        const encabezado = app.querySelector(".ml-encabezado");
        if (encabezado) document.documentElement.style.setProperty("--ml-alto-encabezado", `${encabezado.offsetHeight}px`);
        // Barra de avance: el ancho viene en data-avance (sin {{ }} dentro de style)
        const barra = app.querySelector("[data-avance]");
        if (barra) barra.style.width = `${barra.dataset.avance}%`;
    }

    // Fondo oscuro detrás de la hoja abierta. Va fuera de la lista: no se borra al volver a pintarla.
    const fondo = document.createElement("div");
    fondo.className = "ml-fondo";
    fondo.hidden = true;
    document.body.appendChild(fondo);

    function abrir(articulo, si) {
        const cuerpo = articulo.querySelector(".ml-tarea-cuerpo");
        const detalle = articulo.querySelector(".ml-abierta");
        if (!detalle || cuerpo.disabled) return;
        articulo.classList.toggle("is-abierta", si);
        cuerpo.setAttribute("aria-expanded", si ? "true" : "false");
        detalle.hidden = !si;
        fondo.hidden = !si;
        abierta = si ? articulo.dataset.id : null;
    }

    function cerrarTodas() {
        app.querySelectorAll(".ml-tarea.is-abierta").forEach(function (a) { abrir(a, false); });
        fondo.hidden = true;
        abierta = null;
    }

    function enviar(direccion, datos) {
        const cuerpo = new URLSearchParams(datos);
        cuerpo.append("ver", CFG.vista);
        return fetch(direccion, {
            method: "POST",
            headers: {
                "X-CSRFToken": CFG.csrf,
                "X-Requested-With": "XMLHttpRequest",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            body: cuerpo,
        }).then(function (r) {
            if (r.status === 403 || r.redirected) throw new Error("Tu sesión terminó. Vuelve a entrar.");
            return r.json();
        }).then(function (d) {
            if (!d.ok) throw new Error(d.error || "No se pudo guardar.");
            const terminadasAbiertas = app.querySelector(".ml-terminadas[open]") !== null;
            app.innerHTML = d.lista;
            if (terminadasAbiertas) {
                const t = app.querySelector(".ml-terminadas");
                if (t) t.open = true;
            }
            medirEncabezado();
            pintarPiezas();
            const otra = abierta && app.querySelector(`.ml-tarea[data-id="${abierta}"]`);
            if (otra) abrir(otra, true); else cerrarTodas();   // ya terminada: se cierra su hoja
        });
    }

    // El número que se ve: lo que aún falta por guardar o, si no hay, lo que ya tiene el servidor
    function piezasDe(articulo) {
        const id = articulo.dataset.id;
        return id in pendientes ? pendientes[id] : Number(articulo.dataset.hechas) || 0;
    }

    function pintarPiezas() {
        app.querySelectorAll(".ml-tarea").forEach(function (articulo) {
            const campo = articulo.querySelector(".js-piezas");
            if (!campo) return;
            const valor = piezasDe(articulo);
            campo.textContent = valor;
            articulo.querySelector(".js-menos").disabled = valor <= 0;
            articulo.querySelector(".js-mas").disabled = valor >= Number(articulo.dataset.cantidad);
        });
    }

    function mandarPiezas(id) {
        window.clearTimeout(relojes[id]);
        delete relojes[id];
        if (!(id in pendientes)) return;
        const valor = pendientes[id];
        enFila(function () { return enviar(url(CFG.urlPiezas, id), { piezas: valor }); })
            .catch(function (e) { aviso(e.message); })
            .then(function () {
                if (pendientes[id] === valor) delete pendientes[id];   // ya guardado (o rechazado)
                pintarPiezas();
            });
    }

    function guardarPiezas(id, valor) {
        pendientes[id] = valor;
        window.clearTimeout(relojes[id]);
        relojes[id] = window.setTimeout(function () { mandarPiezas(id); }, 700);
    }

    // Si se apaga la pantalla o se cierra la página antes de guardar, se manda en ese momento
    function mandarYa() {
        Object.keys(relojes).forEach(function (id) {
            window.clearTimeout(relojes[id]);
            delete relojes[id];
            const datos = new URLSearchParams({ piezas: pendientes[id], ver: CFG.vista, csrfmiddlewaretoken: CFG.csrf });
            if (navigator.sendBeacon && navigator.sendBeacon(url(CFG.urlPiezas, id), datos)) {
                delete pendientes[id];
                recargarAlVolver = true;   // al regresar se ve lo que quedó guardado
            } else {
                mandarPiezas(id);
            }
        });
    }
    let recargarAlVolver = false;

    // «Ir a»: brinca al grupo y lo resalta, para que se note aunque toda la lista quepa en pantalla
    function irAGrupo(chip) {
        const destino = document.getElementById(chip.getAttribute("href").slice(1));
        if (!destino) return;
        const encabezado = app.querySelector(".ml-encabezado");
        const arriba = destino.getBoundingClientRect().top + window.scrollY - (encabezado ? encabezado.offsetHeight : 0) - 8;
        const suave = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        window.scrollTo({ top: Math.max(arriba, 0), behavior: suave ? "smooth" : "auto" });

        app.querySelectorAll(".ml-chip.is-elegido").forEach(function (c) { c.classList.remove("is-elegido"); });
        chip.classList.add("is-elegido");
        // El chip elegido queda a la vista en su barra, sin mover la página
        const tira = chip.parentElement;
        tira.scrollTo({ left: chip.offsetLeft - tira.offsetLeft - 14, behavior: suave ? "smooth" : "auto" });
        destino.classList.remove("is-resaltado");
        void destino.offsetWidth;  // reinicia la animación si se toca dos veces
        destino.classList.add("is-resaltado");
        window.clearTimeout(irAGrupo.t);
        irAGrupo.t = window.setTimeout(function () { destino.classList.remove("is-resaltado"); }, 1600);
    }

    app.addEventListener("click", function (e) {
        const chip = e.target.closest(".ml-chip");
        if (chip) {
            e.preventDefault();
            irAGrupo(chip);
            return;
        }

        if (e.target.closest(".js-cerrar")) { cerrarTodas(); return; }

        const marcar = e.target.closest(".js-marcar");
        if (marcar) {
            const id = marcar.closest("[data-id]").dataset.id;
            // Avisa, no bloquea (A5, 09-dic). Designación usa el mismo texto.
            if (marcar.dataset.espera && !window.confirm("El paso anterior no está terminado. ¿Seguro que quieres palomear esta tarea?")) return;
            marcar.disabled = true;
            window.clearTimeout(relojes[id]);   // la ✓ pone todas las piezas: lo anotado ya no hace falta
            delete relojes[id];
            delete pendientes[id];
            if (id === abierta) cerrarTodas();
            enFila(function () { return enviar(url(CFG.urlMarcar, id), { hecho: marcar.dataset.hecho }); })
                .then(function () {
                    if (marcar.dataset.hecho === "1") aviso("Tarea terminada. Puedes deshacerla en «Ya terminadas».");
                })
                .catch(function (err) { marcar.disabled = false; aviso(err.message); });
            return;
        }

        const paso = e.target.closest(".js-menos, .js-mas");
        if (paso) {
            const articulo = paso.closest(".ml-tarea");
            const actual = piezasDe(articulo);
            const valor = Math.min(Math.max(actual + (paso.classList.contains("js-mas") ? 1 : -1), 0),
                Number(articulo.dataset.cantidad));
            if (valor !== actual) {
                guardarPiezas(articulo.dataset.id, valor);
                pintarPiezas();
            }
            return;
        }

        const cuerpo = e.target.closest(".ml-tarea-cuerpo");
        if (cuerpo) {
            const articulo = cuerpo.closest(".ml-tarea");
            const yaAbierta = articulo.classList.contains("is-abierta");
            cerrarTodas();  // solo una a la vez
            if (!yaAbierta) abrir(articulo, true);
        }
    });

    fondo.addEventListener("click", cerrarTodas);
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && abierta) cerrarTodas(); });

    document.addEventListener("visibilitychange", function () {
        if (document.hidden) mandarYa();
        else if (recargarAlVolver) window.location.reload();
    });
    window.addEventListener("pagehide", mandarYa);
    window.addEventListener("pageshow", function (e) { if (e.persisted && recargarAlVolver) window.location.reload(); });
    window.addEventListener("resize", medirEncabezado);
    medirEncabezado();
    pintarPiezas();
})();
