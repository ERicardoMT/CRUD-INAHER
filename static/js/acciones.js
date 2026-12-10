// Acciones declaradas en el HTML con atributos data-*, en lugar de onclick/onsubmit/onchange escritos en
// las plantillas (auditoría 10-dic, 1.6): así la política de seguridad del navegador (CSP) ya no necesita
// permitir scripts en línea. Se carga en todas las páginas (base, piso e impresión).
//
//   <select data-auto-enviar>                     al cambiar, envía su formulario
//   <select data-auto-enviar="sin-rango">         igual, y antes vacía el botón de rango (fechas a mano)
//   <form data-confirmar="¿Seguro?">              pide confirmar antes de enviar
//   <button data-confirmar="¿Seguro?">            pide confirmar antes del clic (enlaces y botones)
//   <button data-llamar="abrirAsignar">           llama a esa función global con el elemento
//   <button data-llamar="enviarSeleccion" data-url="/x/" data-nueva-ventana>   enviarSeleccion(url, true)
//   <button data-llamar="print">                  window.print()
(function () {
    "use strict";

    document.addEventListener("change", function (evento) {
        const campo = evento.target.closest("[data-auto-enviar]");
        if (!campo || !campo.form) return;
        if (campo.dataset.autoEnviar === "sin-rango" && campo.form.elements.rango) campo.form.elements.rango.value = "";
        campo.form.submit();
    });

    document.addEventListener("submit", function (evento) {
        const forma = evento.target;
        if (forma.dataset && forma.dataset.confirmar && !window.confirm(forma.dataset.confirmar)) {
            evento.preventDefault();
            evento.stopImmediatePropagation();  // tampoco lo manda otro script (p. ej. las ventanas del Archivo)
        }
    }, true);

    document.addEventListener("click", function (evento) {
        const confirmar = evento.target.closest("a[data-confirmar], button[data-confirmar], input[data-confirmar]");
        if (confirmar && !window.confirm(confirmar.dataset.confirmar)) {
            evento.preventDefault();
            evento.stopImmediatePropagation();
            return;
        }
        const boton = evento.target.closest("[data-llamar]");
        if (!boton) return;
        const funcion = window[boton.dataset.llamar];
        if (typeof funcion !== "function") return;
        if (boton.dataset.url !== undefined) funcion.call(window, boton.dataset.url, boton.dataset.nuevaVentana !== undefined);
        else funcion.call(window, boton);
    });
})();
