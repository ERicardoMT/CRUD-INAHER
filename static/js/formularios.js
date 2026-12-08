/* Todos los formularios: el aviso de error de un campo se quita en cuanto el campo tiene dato
   (S4, 07-dic: «Captura la guía…» seguía en pantalla después de escribirla). Lo vuelve a revisar el servidor al guardar. */
(function () {
    "use strict";

    function tieneDato(campo) {
        if (campo.type === "checkbox" || campo.type === "radio") {
            return Boolean(campo.form && campo.form.querySelector('[name="' + campo.name + '"]:checked'));
        }
        return Boolean(String(campo.value || "").trim());
    }

    function revisar(e) {
        const campo = e.target;
        if (!campo.name || !tieneDato(campo)) return;
        const bloque = campo.closest(".field-block.has-errors");
        if (bloque) {
            bloque.classList.remove("has-errors");
            bloque.querySelectorAll(".field-error").forEach(function (aviso) { aviso.hidden = true; });
        }
        // Pantallas de piso (Envíos, Vulcanizado): el error va junto al campo
        const caja = campo.parentElement;
        if (caja) caja.querySelectorAll(".px-error").forEach(function (aviso) { aviso.hidden = true; });
    }

    document.addEventListener("input", revisar);
    document.addEventListener("change", revisar);
})();
