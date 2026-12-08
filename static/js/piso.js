/* Pantallas de celular de Envíos y Vulcanizado: fotos, contadores, hoja inferior y autocompletar. */
(function () {
    "use strict";

    // Foto: al elegirla se sube sola (con lo que ya se escribió en la ficha)
    document.querySelectorAll("input[type=file][data-auto-subir]").forEach(function (input) {
        input.addEventListener("change", function () {
            if (!input.files.length) return;
            const tarjeta = input.closest(".px-foto");
            if (tarjeta) tarjeta.insertAdjacentHTML("beforeend", '<span class="px-mini">Subiendo…</span>');
            const form = input.form;
            const accion = form.querySelector("input[name=accion][type=hidden]");
            if (accion) accion.value = "guardar";
            form.submit();
        });
    });

    // Contadores − / +
    document.addEventListener("click", function (e) {
        const boton = e.target.closest("[data-paso]");
        if (!boton) return;
        const input = boton.closest(".px-step").querySelector("input");
        const valor = (parseInt(input.value, 10) || 0) + parseInt(boton.dataset.paso, 10);
        input.value = Math.max(0, valor);
        input.dispatchEvent(new Event("input", { bubbles: true }));
    });

    // Mostrar un campo solo con cierta opción (p. ej. «Otra paquetería»)
    function revisarCondicionales() {
        document.querySelectorAll("[data-mostrar-si]").forEach(function (el) {
            const partes = el.dataset.mostrarSi.split("=");
            const marcado = document.querySelector('input[name="' + partes[0] + '"]:checked');
            el.hidden = !(marcado && marcado.value === partes[1]);
        });
    }
    document.addEventListener("change", revisarCondicionales);
    revisarCondicionales();

    // Ficha de envío: lo que falta se apaga al escribir el dato; sin pendientes, el botón se enciende (S4, 07-dic)
    const faltan = document.querySelector("[data-faltan]");
    if (faltan) {
        const form = faltan.closest("form");
        const boton = form.querySelector("[data-cerrar-envio]");
        const conDato = function (nombre) {
            const campo = form.elements[nombre];
            return Boolean(campo && String(campo.value || "").trim());  // en radios, value es el marcado
        };
        const revisarFaltan = function () {
            faltan.querySelectorAll("[data-falta]").forEach(function (etiqueta) {
                etiqueta.hidden = conDato(etiqueta.dataset.falta);
            });
            const listo = !faltan.querySelector(".px-falta:not([hidden])");
            faltan.querySelector("[data-faltan-lista]").hidden = listo;
            faltan.querySelector("[data-faltan-listo]").hidden = !listo;
            boton.classList.toggle("es-teal", listo);
            if (listo) boton.removeAttribute("aria-disabled");
            else boton.setAttribute("aria-disabled", "true");
        };
        form.addEventListener("input", revisarFaltan);
        form.addEventListener("change", revisarFaltan);
    }

    // Hoja inferior «¿Foráneo o local?»
    const velo = document.getElementById("hojaTipo");
    if (velo) {
        document.querySelectorAll("[data-elegir-tipo]").forEach(function (enlace) {
            enlace.addEventListener("click", function (e) {
                e.preventDefault();
                velo.querySelector("[data-hoja-pedido]").textContent = enlace.dataset.titulo;
                velo.querySelectorAll("form").forEach(function (f) { f.action = enlace.dataset.elegirTipo; });
                velo.hidden = false;
                velo.querySelector(".px-elegir").focus();
            });
        });
        const cerrar = function () { velo.hidden = true; };
        velo.addEventListener("click", function (e) { if (e.target === velo || e.target.closest("[data-cerrar-hoja]")) cerrar(); });
        document.addEventListener("keydown", function (e) { if (e.key === "Escape") cerrar(); });
    }

    // Calendario: al tocar la fecha se abre el selector y al elegir un día se carga solo
    document.querySelectorAll("input[data-calendario]").forEach(function (input) {
        const inicial = input.value;
        input.addEventListener("click", function () {
            if (typeof input.showPicker === "function") {
                try { input.showPicker(); } catch (e) { /* algunos navegadores lo abren solos */ }
            }
        });
        input.addEventListener("change", function () {
            if (input.value && input.value !== inicial) input.form.submit();
        });
    });

    // Lista desplegable que se autocompleta al escribir (modelos de vulcanizado)
    const datos = document.getElementById("moldesJson");
    const moldes = datos ? JSON.parse(datos.textContent) : [];
    const sinAcentos = function (t) { return t.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase(); };
    document.querySelectorAll("[data-combo]").forEach(function (caja) {
        const texto = caja.querySelector("input[type=text]");
        const oculto = caja.querySelector("input[type=hidden]");
        const lista = caja.querySelector(".px-combo-lista");
        const abrirBtn = caja.querySelector("[data-combo-abrir]");
        let activo = -1;

        function pintar(todos) {
            const q = sinAcentos(texto.value.trim());
            const hallados = moldes.filter(function (m) { return todos || !q || sinAcentos(m.modelo).includes(q); }).slice(0, 60);
            lista.innerHTML = "";
            hallados.forEach(function (m) {
                const b = document.createElement("button");
                b.type = "button";
                b.dataset.id = m.id;
                b.innerHTML = "<strong></strong> <small></small>";
                b.querySelector("strong").textContent = m.modelo;
                b.querySelector("small").textContent = m.resumen;
                lista.appendChild(b);
            });
            if (!hallados.length) lista.innerHTML = '<div class="px-mini p-2">Sin coincidencias</div>';
            lista.hidden = false;
            activo = -1;
        }
        function elegir(id) {
            const m = moldes.find(function (x) { return String(x.id) === String(id); });
            if (!m) return;
            texto.value = m.modelo;
            oculto.value = m.id;
            lista.hidden = true;
            texto.form.submit();
        }
        texto.addEventListener("input", function () { oculto.value = ""; pintar(false); });
        texto.addEventListener("focus", function () { pintar(false); });
        if (abrirBtn) {
            // No le quita el foco al texto; el segundo clic cierra la lista (B6, 08-dic)
            abrirBtn.addEventListener("mousedown", function (e) { e.preventDefault(); });
            abrirBtn.addEventListener("click", function () {
                if (!lista.hidden) { lista.hidden = true; return; }
                texto.focus();
                pintar(true);
            });
        }
        lista.addEventListener("mousedown", function (e) { e.preventDefault(); });
        lista.addEventListener("click", function (e) {
            const b = e.target.closest("button[data-id]");
            if (b) elegir(b.dataset.id);
        });
        texto.addEventListener("keydown", function (e) {
            const botones = lista.querySelectorAll("button[data-id]");
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                activo = Math.max(0, Math.min(botones.length - 1, activo + (e.key === "ArrowDown" ? 1 : -1)));
                botones.forEach(function (b, i) { b.classList.toggle("es-activo", i === activo); });
            } else if (e.key === "Enter") {
                e.preventDefault();
                if (botones[activo]) elegir(botones[activo].dataset.id);
                else if (botones.length === 1) elegir(botones[0].dataset.id);
            } else if (e.key === "Escape") {
                lista.hidden = true;
            }
        });
        texto.addEventListener("blur", function () { setTimeout(function () { lista.hidden = true; }, 150); });
    });
})();
