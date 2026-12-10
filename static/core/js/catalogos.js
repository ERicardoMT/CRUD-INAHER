// Abre la pestaña que viene en la dirección (ej. /catalogos/#tab-config después de guardar tarifas)
// y la deja anotada, para que al guardar en una ventana la página regrese a la misma pestaña
(function () {
    const pestanas = document.querySelectorAll('#configTabs [data-bs-toggle="pill"]');
    pestanas.forEach((boton) => boton.addEventListener("shown.bs.tab", () => {
        history.replaceState(null, "", boton.dataset.bsTarget);
    }));
    const destino = window.location.hash;
    if (!destino) return;
    const boton = document.querySelector(`[data-bs-target="${CSS.escape(destino)}"]`);
    if (boton) bootstrap.Tab.getOrCreateInstance(boton).show();
})();
